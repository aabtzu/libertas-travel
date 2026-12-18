"""Trip-level handlers, business logic that route handlers should not own.

Per CLAUDE.md: "Keep LLM calls out of route handlers, they belong in agent
handlers." Routes call into this module; this module owns DB orchestration,
caching policy, and LLM invocation.
"""

from __future__ import annotations

import json
import os
from datetime import date as _date
from datetime import timedelta
from typing import Any

import database as db


def get_card_icon(user_id: int, link: str) -> tuple[dict, int]:
    """Return the cached trip-card icon, computing + persisting on first call.

    Returns (response_body, status_code), same shape every other handler
    in this codebase uses.
    """
    trip = db.get_trip_by_link(user_id, link)
    if not trip:
        return {"error": "Trip not found"}, 404

    itinerary_data = trip.get("itinerary_data") or {}
    if isinstance(itinerary_data, str):
        try:
            itinerary_data = json.loads(itinerary_data)
        except (json.JSONDecodeError, ValueError):
            itinerary_data = {}

    icon = itinerary_data.get("card_icon")
    if not icon:
        # Lazy import, keeps the route file decoupled from the LLM
        # picker so importing routes doesn't pull the LLM client.
        from agents.itinerary.icon_picker import pick_card_icon

        icon = pick_card_icon(trip.get("title", ""), itinerary_data)
        itinerary_data["card_icon"] = icon
        try:
            db.update_trip_itinerary_data(user_id, link, itinerary_data)
        except Exception as e:
            # Persistence failure is non-fatal, recompute next call.
            print(f"[card-icon] failed to persist for {link}: {e}")

    return {"icon": icon}, 200


def _load_trip_with_itinerary(user_id: int, link: str) -> tuple[dict | None, dict]:
    """Fetch a trip + parsed itinerary_data, or (None, {}) if missing."""
    trip = db.get_trip_by_link(user_id, link)
    if not trip:
        return None, {}
    itinerary_data = trip.get("itinerary_data") or {}
    if isinstance(itinerary_data, str):
        try:
            itinerary_data = json.loads(itinerary_data)
        except (json.JSONDecodeError, ValueError):
            itinerary_data = {}
    return trip, itinerary_data


def generate_writeup_for_trip(user_id: int, link: str, directive: str = "") -> tuple[dict, int]:
    """Generate an AI narrative write-up for a trip, using the user's style
    profile + writing samples if present."""
    trip, itinerary_data = _load_trip_with_itinerary(user_id, link)
    if not trip:
        return {"error": "Trip not found"}, 404

    from agents.trips.writeup import generate_writeup

    style_profile = None
    writing_samples = ""
    profile = db.get_user_profile(user_id)
    if profile:
        style_profile = profile.get("style_profile")
        writing_samples = profile.get("writing_samples", "")

    try:
        text, included_titles = generate_writeup(
            trip.get("title", "Trip"),
            itinerary_data,
            style_profile=style_profile,
            writing_samples=writing_samples,
            directive=directive,
            trip_type=trip.get("trip_type", "itinerary"),
        )
    except Exception as e:
        return {"error": f"Write-up generation failed: {e}"}, 500

    # Persist so the /w/ public page uses this version without regenerating.
    # writeup_titles is only set when a directive was used, so Quick Links
    # stay filtered to that subset. Without a directive, clear it so Quick
    # Links show all items regardless of when the write-up was generated.
    itinerary_data["writeup"] = text
    if directive:
        itinerary_data["writeup_titles"] = included_titles
    else:
        itinerary_data.pop("writeup_titles", None)
    try:
        db.update_trip_itinerary_data(user_id, link, itinerary_data)
    except Exception as e:
        print(f"[writeup] failed to persist for {link}: {e}")

    return {"writeup": text, "personalized": bool(style_profile)}, 200


def fill_links_for_trip(user_id: int, link: str) -> tuple[dict, int]:
    """Fill in missing locations / website URLs / Google Maps URLs across
    every item in a trip. Trip title is passed for LLM context so
    ambiguous item names ("Marienplatz", "Hofbräuhaus") resolve to the
    right city instead of the geocoder's silent guess."""
    trip, itinerary_data = _load_trip_with_itinerary(user_id, link)
    if not trip:
        return {"error": "Trip not found"}, 404

    from agents.trips.link_resolver import fill_missing_links

    try:
        result = fill_missing_links(itinerary_data, trip_title=trip.get("title", ""))
        db.update_trip_itinerary_data(user_id, link, itinerary_data)
    except Exception as e:
        return {"error": f"Link resolution failed: {e}"}, 500
    return result, 200


def clone_ideas_between_trips(user_id: int, source_link: str, target_link: str) -> tuple[dict, int]:
    """Clone every idea from a public source trip into a target trip."""
    if not source_link or not target_link:
        return {"error": "source_link and target_link required"}, 400

    owner_id = db.get_trip_owner(source_link)
    if not owner_id:
        return {"error": "Source trip not found"}, 404

    source = db.get_trip_by_link(owner_id, source_link)
    if not source or not source.get("is_public"):
        return {"error": "Source trip not found"}, 404

    source_data = source.get("itinerary_data") or {}
    if isinstance(source_data, str):
        try:
            source_data = json.loads(source_data)
        except (json.JSONDecodeError, ValueError):
            source_data = {}

    source_ideas = source_data.get("ideas", [])
    if not source_ideas:
        return {"error": "No ideas to clone"}, 400

    added = 0
    for idea in source_ideas:
        db.add_item_to_trip(user_id, target_link, idea)
        added += 1
    return {"added": added}, 200


def merge_trips_handler(
    user_id: int, source_link: str, target_link: str, action: str, mode: str = "ideas"
) -> tuple[dict, int]:
    """Copy (or move) all items from source trip to target trip.

    action: 'copy' or 'move'. For 'move', source trip is deleted after transfer.
    mode:
      'ideas'      - flatten all source items into target's ideas pile (default)
      'with_dates' - append source days to target's days list, preserving structure
    Only works on trips the user owns.
    """
    if action not in ("copy", "move"):
        return {"error": "action must be 'copy' or 'move'"}, 400
    if mode not in ("ideas", "with_dates"):
        return {"error": "mode must be 'ideas' or 'with_dates'"}, 400
    if not source_link or not target_link:
        return {"error": "source_link and target_link required"}, 400
    if source_link == target_link:
        return {"error": "Source and target must be different trips"}, 400

    # Normalize links
    if not source_link.endswith(".html"):
        source_link = source_link + ".html"
    if not target_link.endswith(".html"):
        target_link = target_link + ".html"

    source_owner = db.get_trip_owner(source_link)
    if not source_owner or source_owner != user_id:
        return {"error": "Source trip not found or not owned by you"}, 404

    target_owner = db.get_trip_owner(target_link)
    if not target_owner or target_owner != user_id:
        return {"error": "Target trip not found or not owned by you"}, 404

    source, source_data = _load_trip_with_itinerary(user_id, source_link)
    if not source:
        return {"error": "Source trip not found"}, 404

    if mode == "with_dates":
        # Append source's day entries (with their items) to target's days list.
        source_days = source_data.get("days", [])
        if not source_days:
            return {"error": "Source trip has no day entries to merge"}, 400

        target, target_data = _load_trip_with_itinerary(user_id, target_link)
        if not target:
            return {"error": "Target trip not found"}, 404

        target_days = target_data.get("days", [])

        # Backfill date fields on target days that only have day_number.
        # Without this, update_trip_itinerary_data recalculates start_date from
        # min(day_dates), skips dateless days, and overwrites with the source date.
        target_start = target_data.get("start_date")
        if target_start and any(not d.get("date") for d in target_days):
            try:
                ts = _date.fromisoformat(target_start)
                for i, day in enumerate(target_days):
                    if not day.get("date"):
                        day["date"] = (ts + timedelta(days=i)).isoformat()
            except ValueError:
                pass

        target_days.extend(source_days)
        target_data["days"] = target_days

        # Also carry over any ideas from source
        source_ideas = source_data.get("ideas", [])
        if source_ideas:
            target_data.setdefault("ideas", []).extend(source_ideas)

        db.update_trip_itinerary_data(user_id, target_link, target_data)
        added = sum(len(d.get("items", [])) for d in source_days) + len(source_ideas)
    else:
        # Flatten all source items (day items + ideas) into target's ideas pile
        items: list[dict] = []
        for day in source_data.get("days", []):
            items.extend(day.get("items", []))
        items.extend(source_data.get("ideas", []))

        if not items:
            return {"error": "Source trip has no items to transfer"}, 400

        for item in items:
            db.add_item_to_trip(user_id, target_link, item)
        added = len(items)

    if action == "move":
        db.delete_trip(user_id, source_link)

    return {"added": added, "deleted_source": action == "move"}, 200


def regenerate_trip_map(user_id: int, link: str) -> tuple[dict, int]:
    """Recompute the map for a trip, used by the "Regen Map" button."""
    trip, itinerary_data = _load_trip_with_itinerary(user_id, link)
    if not trip:
        return {"error": "Trip not found"}, 404
    if not itinerary_data:
        return {"error": "No itinerary data available for this trip"}, 400

    # Drop any cached map data so the mapper recomputes from scratch
    if "map_data" in itinerary_data:
        del itinerary_data["map_data"]
        db.update_trip_itinerary_data(user_id, link, itinerary_data)

    # Lazy imports, geocoding pulls heavy deps, only loaded when needed
    from agents.create.handler import _convert_to_itinerary
    from agents.itinerary.mapper import ItineraryMapper

    itinerary = _convert_to_itinerary(
        {"itinerary_data": itinerary_data, "title": trip.get("title", "Trip")}
    )
    if not itinerary:
        return {"error": "Could not parse itinerary data"}, 400

    db.update_trip_map_status(user_id, link, "processing", None)
    try:
        mapper = ItineraryMapper()
        map_data = mapper.create_map_data(itinerary)
        itinerary_data["map_data"] = map_data
        db.update_trip_itinerary_data(user_id, link, itinerary_data)
        db.update_trip_map_status(user_id, link, "ready", None)
        markers_count = len(map_data.get("markers", []))
        return {"message": f"Map regenerated with {markers_count} locations."}, 200
    except Exception as e:
        db.update_trip_map_status(user_id, link, "error", str(e))
        return {"error": f"Geocoding failed: {e}"}, 500


def extract_user_writing_style(user_id: int, samples: str) -> tuple[dict, int]:
    """Run style extraction on samples and persist alongside the user profile."""
    if not samples or len(samples) < 50:
        return {"error": "Provide at least a few sentences of writing samples"}, 400

    from agents.trips.writeup import extract_style_profile

    try:
        profile_dict: dict[str, Any] = extract_style_profile(samples)
    except Exception as e:
        return {"error": f"Style extraction failed: {e}"}, 500

    existing = db.get_user_profile(user_id) or {}
    existing["style_profile"] = profile_dict
    existing["writing_samples"] = samples
    existing["samples_preview"] = samples[:200]
    db.set_user_profile(user_id, existing)

    return {"profile": profile_dict}, 200


def view_chat_handler(user_id: int, link: str, message: str, history: list) -> tuple[dict, int]:
    """Answer read-only questions about a trip using the trip content as context.

    No tools, no mutations - just Q&A grounded in the trip data.
    """
    from agents.common.llm import HAIKU, make_llm

    trip = db.get_trip_by_link(user_id, link)
    if not trip:
        # Allow public trips to be chatted about without auth
        trip = db.get_trip_by_link(1, link)
    if not trip:
        return {"error": "Trip not found"}, 404

    itinerary_data = trip.get("itinerary_data") or {}
    if isinstance(itinerary_data, str):
        try:
            itinerary_data = json.loads(itinerary_data)
        except (json.JSONDecodeError, ValueError):
            itinerary_data = {}

    # Build a compact text summary of the trip for the system prompt
    title = trip.get("title", "")
    days = itinerary_data.get("days", [])
    ideas = itinerary_data.get("ideas", [])

    day_lines = []
    for day in days:
        label = day.get("date") or day.get("label") or ""
        for item in day.get("items", []):
            day_lines.append(
                f"- [{label}] {item.get('title', '')} ({item.get('category', '')}): {item.get('notes', '')[:120]}"
            )

    idea_lines = [
        f"- {i.get('title', '')} ({i.get('category', '')}): {i.get('notes', '')[:80]}"
        for i in ideas
    ]

    trip_text = f"Trip: {title}\n\nItinerary:\n" + "\n".join(day_lines[:80])
    if idea_lines:
        trip_text += "\n\nIdeas pile:\n" + "\n".join(idea_lines[:20])

    system_prompt = (
        "You are a helpful assistant answering questions about this travel itinerary. "
        "Only use the information provided. Be concise.\n\n" + trip_text
    )

    daily_limit = int(os.environ.get("DAILY_TOKEN_LIMIT", "150000"))
    usage = db.get_daily_usage(user_id)
    if usage["total_tokens"] >= daily_limit:
        return {
            "error": "Daily usage limit reached. Try again tomorrow.",
            "limit_exceeded": True,
        }, 429

    bot = make_llm(model=HAIKU, max_tokens=512)
    msgs = []
    for h in history[-6:]:
        content = h.get("content", "").strip()
        if content:
            msgs.append({"role": h.get("role", "user"), "content": content})
    msgs.append({"role": "user", "content": message})

    try:
        response = bot.call_api(
            system_prompt=system_prompt, messages=msgs, return_full_response=True
        )
        reply = "".join(b.text for b in response.content if hasattr(b, "text"))
        try:
            db.log_token_usage(
                user_id,
                getattr(response.usage, "input_tokens", 0),
                getattr(response.usage, "output_tokens", 0),
            )
        except Exception:
            pass
        return {"success": True, "response": reply}, 200
    except Exception as e:
        return {"error": f"Chat error: {e}"}, 500
