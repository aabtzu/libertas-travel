"""Look up an item's official website and Google Maps place link on the web."""

from __future__ import annotations

import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from urllib.parse import urlparse

from agents.common.llm import make_web_search_bot

LOOKUP_WORKERS = int(os.environ.get("LINK_LOOKUP_WORKERS", "5"))
MAX_LOOKUPS_PER_RUN = int(os.environ.get("LINK_LOOKUP_MAX_ITEMS", "20"))

_MAPS_HOSTS = ("maps.app.goo.gl", "goo.gl")
_JSON_OBJECT = re.compile(r"\{.*\}", re.DOTALL)
_PROMPT = (
    "Find the official website and the Google Maps place link for this venue.\n"
    "Venue: {title}\nLocation: {location}\nTrip: {trip}\n\n"
    "Search the web. Use only URLs you saw in search results. Do not guess. "
    'Reply with ONLY this JSON: {{"website": "<url or null>", "maps": "<url or null>"}}. '
    "The website must be the venue's own site, not a review or booking aggregator."
)


def _is_http(url: Any) -> bool:
    return isinstance(url, str) and urlparse(url).scheme in ("http", "https")


def _is_maps_url(url: Any) -> bool:
    if not _is_http(url):
        return False
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    if host in _MAPS_HOSTS:
        return True
    return "google." in host and (host.startswith("maps.") or parsed.path.startswith("/maps"))


def parse_lookup_reply(text: str) -> dict[str, str]:
    """Extract validated website and maps URLs from the model reply."""
    match = _JSON_OBJECT.search(text or "")
    if not match:
        return {}
    try:
        data = json.loads(match.group(0))
    except ValueError:
        return {}
    found = {}
    if _is_http(data.get("website")) and not _is_maps_url(data["website"]):
        found["website"] = data["website"]
    if _is_maps_url(data.get("maps")):
        found["maps"] = data["maps"]
    return found


def lookup_item(item: dict, trip_title: str) -> dict[str, str] | None:
    """Return found URLs for one item, or None if the lookup itself failed."""
    reply = make_web_search_bot().search(
        _PROMPT.format(
            title=item.get("title", ""),
            location=item.get("location", "") or "unknown",
            trip=trip_title or "unknown",
        )
    )
    if reply.startswith(("Search failed", "No answer found")):
        print(f"[LINKS] Web lookup failed for {item.get('title')}: {reply[:120]}")
        return None
    return parse_lookup_reply(reply)


def lookup_items(items: list[dict], trip_title: str) -> list[dict[str, str] | None]:
    """Look up several items in parallel, preserving order."""
    with ThreadPoolExecutor(max_workers=LOOKUP_WORKERS) as pool:
        return list(pool.map(lambda i: lookup_item(i, trip_title), items))
