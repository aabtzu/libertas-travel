"""Keep the items inside each itinerary day in chronological order."""

from __future__ import annotations

import re
from typing import Any

_TIME_PATTERN = re.compile(r"^\s*(\d{1,2}):(\d{2})")
_UNTIMED = (1, 0)


def _sort_key(item: dict[str, Any]) -> tuple[int, int]:
    """Timed items sort by minutes since midnight. Untimed items come after them."""
    match = _TIME_PATTERN.match(str(item.get("time") or ""))
    if not match:
        return _UNTIMED
    return (0, int(match.group(1)) * 60 + int(match.group(2)))


def sort_days_by_time(itinerary_data: dict[str, Any] | None) -> None:
    """Sort each day's items by start time, in place. Ties keep their existing order."""
    for day in (itinerary_data or {}).get("days") or []:
        items = day.get("items")
        if isinstance(items, list) and len(items) > 1:
            items.sort(key=_sort_key)
