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


def _resolve_day_date(day: dict, trip_start: str | None, index: int) -> str | None:
    """Return an ISO date string for a day, deriving it from trip_start + index if needed."""
    if day.get("date"):
        return day["date"]
    if not trip_start:
        return None
    try:
        return (_date.fromisoformat(trip_start) + timedelta(days=index)).isoformat()
    except ValueError:
        return None


def _merge_days_by_date(
    target_days: list[dict],
    target_start: str | None,
    source_days: list[dict],
    source_start: str | None,
) -> list[dict]:
    """Merge two day lists into a single date-sorted list.

    Days that share the same date are combined (items appended).
    Days without a resolvable date are appended after all dated days.
    """
    by_date: dict[str, dict] = {}
    undated: list[dict] = []

    for i, day in enumerate(target_days):
        d = _resolve_day_date(day, target_start, i)
        if d:
            if d not in by_date:
                by_date[d] = {"date": d, "day_number": 0, "items": []}
            by_date[d]["items"].extend(day.get("items", []))
        else:
            undated.append(day)

    for i, day in enumerate(source_days):
        d = _resolve_day_date(day, source_start, i)
        if d:
            if d not in by_date:
                by_date[d] = {"date": d, "day_number": 0, "items": []}
            by_date[d]["items"].extend(day.get("items", []))
        else:
            undated.append(day)

    sorted_days = sorted(by_date.values(), key=lambda x: x["date"])
    sorted_days.extend(undated)
    for i, day in enumerate(sorted_days):
        day["day_number"] = i + 1
    return sorted_days


def _parse_start_from_dates_field(dates: str) -> str | None:
    """Extract the start date from a trips-table dates string like '2027-01-16 - 2027-01-31'."""
    if not dates:
        return None
    part = dates.split(" - ")[0].strip()
    try:
        _date.fromisoformat(part)
        return part
    except ValueError:
        return None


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
        source_days = source_data.get("days", [])
        if not source_days:
            return {"error": "Source trip has no day entries to merge"}, 400

        target, target_data = _load_trip_with_itinerary(user_id, target_link)
        if not target:
            return {"error": "Target trip not found"}, 404

        target_days = target_data.get("days", [])
        source_ideas = source_data.get("ideas", [])

        # Resolve each trip's start date, falling back to the trips-table dates column.
        target_start = target_data.get("start_date") or _parse_start_from_dates_field(
            target.get("dates", "")
        )
        source_start = source_data.get("start_date") or _parse_start_from_dates_field(
            source.get("dates", "")
        )

        merged_days = _merge_days_by_date(target_days, target_start, source_days, source_start)
        target_data["days"] = merged_days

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
    """Answer questions and make edits to a trip via tool-use.

    The LLM can call trip-editing tools (update dates, move/delete/add items)
    as well as answer read-only questions. Any mutations are saved immediately
    and the response includes reload=True so the client refreshes.
    """
    from agents.common.llm import HAIKU, make_llm

    # DB stores links with .html suffix; URL path params arrive without it.
    if not link.endswith(".html"):
        link = link + ".html"

    trip = db.get_trip_by_link(user_id, link)
    can_edit = trip is not None
    if not trip:
        trip = db.get_trip_by_link(1, link)
    if not trip:
        return {"error": "Trip not found"}, 404

    itinerary_data = trip.get("itinerary_data") or {}
    if isinstance(itinerary_data, str):
        try:
            itinerary_data = json.loads(itinerary_data)
        except (json.JSONDecodeError, ValueError):
            itinerary_data = {}

    daily_limit = int(os.environ.get("DAILY_TOKEN_LIMIT", "150000"))
    usage = db.get_daily_usage(user_id)
    if usage["total_tokens"] >= daily_limit:
        return {
            "success": True,
            "response": "You've reached your daily usage limit. Try again tomorrow.",
            "reload": False,
        }, 200

    title = trip.get("title", "")
    days = itinerary_data.get("days", [])
    ideas = itinerary_data.get("ideas", [])
    start_date = itinerary_data.get("start_date", "")
    end_date = itinerary_data.get("end_date", "")

    day_lines = []
    for i, day in enumerate(days):
        label = day.get("date") or f"Day {day.get('day_number', i + 1)}"
        for j, item in enumerate(day.get("items", [])):
            day_lines.append(
                f"  day_index={i} item_index={j} [{label}] {item.get('title', '')} ({item.get('category', '')})"
            )

    idea_lines = [
        f"  idea_index={k} {idea.get('title', '')} ({idea.get('category', '')})"
        for k, idea in enumerate(ideas)
    ]

    trip_summary = f"Trip: {title}\nDates: {start_date} to {end_date}\n\nDays:\n"
    trip_summary += "\n".join(day_lines[:100]) or "  (no days yet)"
    if idea_lines:
        trip_summary += "\n\nIdeas pile:\n" + "\n".join(idea_lines[:30])

    edit_note = (
        (
            "You can edit this trip using the provided tools. "
            "When asked to move, delete, or add items, or to change dates, use the tools. Do not just describe what to do."
        )
        if can_edit
        else ("This is a shared trip you do not own. You can answer questions but cannot edit it.")
    )

    system_prompt = (
        f"You are a helpful assistant for a travel itinerary. {edit_note}\n\n"
        f"Be concise. When an edit is complete, confirm briefly what you did.\n\n"
        f"{trip_summary}"
    )

    # --- Tool definitions ---
    tools = []
    if can_edit:
        tools = [
            {
                "name": "update_trip_dates",
                "description": (
                    "Change the trip's start and/or end date. Existing days that have "
                    "explicit date fields will keep their dates; dateless days get new "
                    "dates calculated from the new start. Use when the user wants to "
                    "shift the trip start, extend, or shorten the trip."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "start_date": {
                            "type": "string",
                            "description": "New start date YYYY-MM-DD (omit to keep current)",
                        },
                        "end_date": {
                            "type": "string",
                            "description": "New end date YYYY-MM-DD (omit to keep current)",
                        },
                    },
                },
            },
            {
                "name": "move_item",
                "description": (
                    "Move an item from its current day to a different day, or to/from the ideas pile. "
                    "Use day_index=-1 to target the ideas pile."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "from_day_index": {
                            "type": "integer",
                            "description": "Source day index (0-based), or -1 for ideas pile",
                        },
                        "from_item_index": {
                            "type": "integer",
                            "description": "Item index within the source day/ideas",
                        },
                        "to_day_index": {
                            "type": "integer",
                            "description": "Destination day index (0-based), or -1 for ideas pile",
                        },
                    },
                    "required": ["from_day_index", "from_item_index", "to_day_index"],
                },
            },
            {
                "name": "delete_item",
                "description": "Permanently delete an item from a day or the ideas pile.",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "day_index": {
                            "type": "integer",
                            "description": "Day index (0-based), or -1 for ideas pile",
                        },
                        "item_index": {
                            "type": "integer",
                            "description": "Item index within the day/ideas",
                        },
                    },
                    "required": ["day_index", "item_index"],
                },
            },
            {
                "name": "add_item",
                "description": "Add a new item to a specific day or to the ideas pile.",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "day_index": {
                            "type": "integer",
                            "description": "Day index (0-based), or -1 for ideas pile",
                        },
                        "title": {"type": "string"},
                        "category": {
                            "type": "string",
                            "description": "meal, hotel, activity, attraction, flight, transport, or other",
                        },
                        "time": {"type": "string", "description": "HH:MM (optional)"},
                        "notes": {"type": "string", "description": "Optional notes"},
                    },
                    "required": ["day_index", "title"],
                },
            },
            {
                "name": "rename_trip",
                "description": "Rename the trip.",
                "input_schema": {
                    "type": "object",
                    "properties": {"title": {"type": "string"}},
                    "required": ["title"],
                },
            },
            {
                "name": "set_day_date",
                "description": (
                    "Change the date on an existing day without moving its items. "
                    "Use to correct a wrong date on a specific day (e.g. Day 9 shows Feb 21 but should be Feb 20)."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "day_index": {
                            "type": "integer",
                            "description": "0-based index of the day to update.",
                        },
                        "date": {
                            "type": "string",
                            "description": "New date in YYYY-MM-DD format.",
                        },
                    },
                    "required": ["day_index", "date"],
                },
            },
            {
                "name": "insert_day",
                "description": (
                    "Insert a new empty day at a specific position in the trip. "
                    "Use this to add a missing day between existing days (e.g. inserting Feb 20 "
                    "between Feb 19 and Feb 21). Pass after_day_index=-1 to prepend before all days, "
                    "or after_day_index=N to insert after day N (0-based). "
                    "All days after the insertion point are renumbered. "
                    "To append at the end, pass after_day_index equal to len(days)-1."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "after_day_index": {
                            "type": "integer",
                            "description": "Insert after this day index (0-based). -1 means prepend.",
                        },
                        "date": {
                            "type": "string",
                            "description": "Date for the new day in YYYY-MM-DD format (required).",
                        },
                    },
                    "required": ["after_day_index", "date"],
                },
            },
        ]

    _mutated = [False]

    def tool_handler(name: str, inputs: dict) -> str:
        nonlocal itinerary_data
        d = itinerary_data
        cur_days = d.get("days", [])
        cur_ideas = d.get("ideas", [])

        if name == "update_trip_dates":
            new_start = inputs.get("start_date") or d.get("start_date", "")
            new_end = inputs.get("end_date") or d.get("end_date", "")
            if not new_start:
                return json.dumps({"error": "No start_date provided or already set"})
            try:
                ts = _date.fromisoformat(new_start)
                te = _date.fromisoformat(new_end) if new_end else ts
            except ValueError as exc:
                return json.dumps({"error": str(exc)})
            d["start_date"] = new_start
            d["end_date"] = new_end or new_start

            # Backfill dates on dateless days based on new start.
            for i, day in enumerate(cur_days):
                if not day.get("date"):
                    day["date"] = (ts + timedelta(days=i)).isoformat()

            # If new start is earlier, prepend empty days.
            if cur_days:
                first_date = cur_days[0].get("date", new_start)
                try:
                    fd = _date.fromisoformat(first_date)
                    if ts < fd:
                        extra = (fd - ts).days
                        new_days = []
                        for i in range(extra):
                            new_days.append(
                                {
                                    "day_number": i + 1,
                                    "date": (ts + timedelta(days=i)).isoformat(),
                                    "items": [],
                                }
                            )
                        for i, day in enumerate(cur_days):
                            day["day_number"] = extra + i + 1
                            new_days.append(day)
                        d["days"] = new_days
                        cur_days = new_days
                except ValueError:
                    pass

            # Extend end if new_end is later.
            if cur_days:
                last_date = cur_days[-1].get("date", d["end_date"])
                try:
                    ld = _date.fromisoformat(last_date)
                    if te > ld:
                        extra = (te - ld).days
                        for i in range(1, extra + 1):
                            cur_days.append(
                                {
                                    "day_number": len(cur_days) + 1,
                                    "date": (ld + timedelta(days=i)).isoformat(),
                                    "items": [],
                                }
                            )
                except ValueError:
                    pass

            _mutated[0] = True
            return json.dumps(
                {"ok": True, "start_date": d["start_date"], "end_date": d["end_date"]}
            )

        if name == "move_item":
            fi = inputs["from_day_index"]
            fii = inputs["from_item_index"]
            ti = inputs["to_day_index"]
            src = (
                cur_ideas
                if fi == -1
                else (cur_days[fi]["items"] if 0 <= fi < len(cur_days) else None)
            )
            if src is None or fii < 0 or fii >= len(src):
                return json.dumps({"error": "Invalid source index"})
            item = src.pop(fii)
            if ti == -1:
                cur_ideas.append(item)
                d["ideas"] = cur_ideas
            elif 0 <= ti < len(cur_days):
                cur_days[ti].setdefault("items", []).append(item)
            else:
                src.insert(fii, item)
                return json.dumps({"error": "Invalid destination day_index"})
            _mutated[0] = True
            return json.dumps({"ok": True, "moved": item.get("title", "")})

        if name == "delete_item":
            di = inputs["day_index"]
            ii = inputs["item_index"]
            src = (
                cur_ideas
                if di == -1
                else (cur_days[di]["items"] if 0 <= di < len(cur_days) else None)
            )
            if src is None or ii < 0 or ii >= len(src):
                return json.dumps({"error": "Invalid index"})
            removed = src.pop(ii)
            _mutated[0] = True
            return json.dumps({"ok": True, "deleted": removed.get("title", "")})

        if name == "add_item":
            di = inputs["day_index"]
            new_item = {
                "title": inputs["title"],
                "category": inputs.get("category", "other"),
                "time": inputs.get("time"),
                "notes": inputs.get("notes"),
            }
            if di == -1:
                cur_ideas.append(new_item)
                d["ideas"] = cur_ideas
            elif 0 <= di < len(cur_days):
                cur_days[di].setdefault("items", []).append(new_item)
            else:
                return json.dumps({"error": "Invalid day_index"})
            _mutated[0] = True
            return json.dumps({"ok": True, "added": new_item["title"]})

        if name == "rename_trip":
            d["title"] = inputs["title"]
            _mutated[0] = True
            return json.dumps({"ok": True, "title": inputs["title"]})

        if name == "set_day_date":
            di = inputs.get("day_index")
            new_date = inputs.get("date", "")
            if di is None or not new_date:
                return json.dumps({"error": "day_index and date are required"})
            if di < 0 or di >= len(cur_days):
                return json.dumps({"error": f"day_index {di} out of range"})
            cur_days[di]["date"] = new_date
            # Keep end_date consistent.
            cur_end = d.get("end_date", "")
            if not cur_end or new_date > cur_end:
                d["end_date"] = new_date
            _mutated[0] = True
            return json.dumps({"ok": True, "day_index": di, "date": new_date})

        if name == "insert_day":
            after_idx = inputs.get("after_day_index", len(cur_days) - 1)
            new_date = inputs.get("date", "")
            if not new_date:
                return json.dumps({"error": "date is required"})
            insert_pos = after_idx + 1  # 0-based position to insert
            new_day: dict = {"day_number": insert_pos + 1, "date": new_date, "items": []}
            cur_days.insert(insert_pos, new_day)
            # Renumber all days after the insertion point.
            for i in range(insert_pos + 1, len(cur_days)):
                cur_days[i]["day_number"] = i + 1
            d["days"] = cur_days
            # Update end_date if the new day is later than the current end.
            cur_end = d.get("end_date", "")
            if not cur_end or new_date > cur_end:
                d["end_date"] = new_date
            _mutated[0] = True
            return json.dumps({"ok": True, "day_number": new_day["day_number"], "date": new_date})

        return json.dumps({"error": f"Unknown tool: {name}"})

    msgs = []
    for h in history[-6:]:
        content = h.get("content", "").strip()
        if content:
            msgs.append({"role": h.get("role", "user"), "content": content})
    msgs.append({"role": "user", "content": message})

    bot = make_llm(model=HAIKU, max_tokens=1024)

    try:
        if tools:
            # run_tool_loop returns (text: str, full_response).
            reply, full_response = bot.run_tool_loop(
                system_prompt=system_prompt,
                messages=msgs,
                tools=tools,
                tool_handler=tool_handler,
                max_iters=6,
            )
            try:
                db.log_token_usage(
                    user_id,
                    getattr(full_response.usage, "input_tokens", 0),
                    getattr(full_response.usage, "output_tokens", 0),
                )
            except Exception:
                pass
        else:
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

        if _mutated[0]:
            db.update_trip_itinerary_data(user_id, link, itinerary_data)
            if trip and not trip.get("is_draft", True):
                from agents.create.handler import _generate_trip_html

                _generate_trip_html(trip, link)

        return {
            "success": True,
            "response": reply,
            "reload": _mutated[0],
        }, 200
    except Exception:
        return {
            "success": True,
            "response": "Something went wrong. Please try again.",
            "reload": False,
        }, 200
