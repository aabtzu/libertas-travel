"""Resolve missing website URLs, Google Maps links, and locations for trip items."""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import quote

from agents.common.llm import SONNET, make_llm
from agents.trips.web_lookup import MAX_LOOKUPS_PER_RUN, lookup_items


def fill_missing_links(itinerary_data: dict[str, Any], trip_title: str = "") -> dict:
    """Fill in missing location, website, and Google Maps URL fields on all
    items in a trip. Order matters: locations are filled FIRST so the
    other fillers can use the freshly-added city for disambiguation.

    Why locations matter: with no location, the geocoder uses just the
    item title. That works for "Hohenschwangau Castle" but breaks for
    ambiguous names like "Marienplatz" (Munich, Cologne, Stuttgart, ...)
    or "Hofbräuhaus", the geocoder picks the wrong city silently and the
    map ends up with markers in the wrong country.

    Returns counts: locations_added, websites_added, maps_added,
    maps_search_links_added, lookup_failed, skipped.
    """
    all_items = list(itinerary_data.get("ideas", []))
    for day in itinerary_data.get("days", []):
        all_items.extend(day.get("items", []))

    locations_added = _fill_missing_locations(all_items, trip_title)
    return {"locations_added": locations_added, **_fill_links_from_web(all_items, trip_title)}


def _fill_missing_locations(items: list[dict], trip_title: str) -> int:
    """For each item with no location, ask the LLM for a 'City, Country'
    string. Trip-level context (title + the locations of items that DO
    have one) is passed in so the model can infer the right city for
    ambiguous titles."""
    need_location = [i for i in items if not (i.get("location") or "").strip()]
    if not need_location:
        return 0

    # Collect known locations to give the model trip-level context
    known_locations = sorted(
        {(i.get("location") or "").strip() for i in items if (i.get("location") or "").strip()}
    )
    context_lines = []
    if trip_title:
        context_lines.append(f"Trip: {trip_title}")
    if known_locations:
        context_lines.append("Other items in this trip are located in:")
        for loc in known_locations[:10]:
            context_lines.append(f"  - {loc}")
    context = "\n".join(context_lines) if context_lines else "(no other context)"

    titles = "\n".join(f"- {i.get('title', '')}" for i in need_location if i.get("title"))

    try:
        llm = make_llm(model=SONNET, max_tokens=1024)
        response = llm.call_api(
            system_prompt=(
                "You assign a 'City, Country' location to travel itinerary items. "
                "Return ONLY a JSON object mapping each item title (verbatim) to "
                'a "City, Country" string. If you cannot determine the city with '
                "high confidence, OMIT that item from the response, never guess. "
                "Use the trip context to disambiguate names that exist in multiple "
                "cities. No markdown fences, no commentary."
            ),
            messages=[
                {
                    "role": "user",
                    "content": (f"{context}\n\nFill in 'City, Country' for these items:\n{titles}"),
                }
            ],
            return_full_response=True,
        )
        text = response.content[0].text.strip()
        text = re.sub(r"^```\w*\n?", "", text)
        text = re.sub(r"\n?```$", "", text)
        suggestions = json.loads(text)
    except Exception as e:
        print(f"[LINKS] Location fill failed: {e}")
        return 0

    added = 0
    for item in need_location:
        suggested = suggestions.get(item.get("title", ""))
        if isinstance(suggested, str) and "," in suggested:
            item["location"] = suggested.strip()
            added += 1
    return added


_MAPS_SEARCH_PREFIX = "https://www.google.com/maps/search/"


def _needs_web_lookup(item: dict) -> bool:
    website = str(item.get("website") or "")
    maps = str(item.get("google_maps_link") or "")
    return (
        not website
        or "google.com/search" in website
        or not maps
        or maps.startswith(_MAPS_SEARCH_PREFIX)
    )


def _fill_links_from_web(items: list[dict], trip_title: str) -> dict:
    """Search the web for each item's website and Google Maps link.

    Only URLs the search returned are stored. Items with no maps link
    afterwards get a Google Maps search URL so the link still opens."""
    candidates = [i for i in items if i.get("title") and _needs_web_lookup(i)]
    skipped = max(0, len(candidates) - MAX_LOOKUPS_PER_RUN)
    candidates = candidates[:MAX_LOOKUPS_PER_RUN]

    websites_added = maps_added = lookup_failed = 0
    for item, found in zip(candidates, lookup_items(candidates, trip_title), strict=True):
        if found is None:
            lookup_failed += 1
            continue
        website = str(item.get("website") or "")
        if found.get("website") and (not website or "google.com/search" in website):
            item["website"] = found["website"]
            websites_added += 1
        maps = str(item.get("google_maps_link") or "")
        if found.get("maps") and (not maps or maps.startswith(_MAPS_SEARCH_PREFIX)):
            item["google_maps_link"] = found["maps"]
            maps_added += 1

    search_links_added = 0
    for item in items:
        if item.get("title") and not item.get("google_maps_link"):
            query = quote(f"{item['title']} {item.get('location', '')}".strip())
            item["google_maps_link"] = f"{_MAPS_SEARCH_PREFIX}?api=1&query={query}"
            search_links_added += 1

    return {
        "websites_added": websites_added,
        "maps_added": maps_added,
        "maps_search_links_added": search_links_added,
        "lookup_failed": lookup_failed,
        "skipped": skipped,
    }
