"""Find the trip a user is currently on, so the app can open it directly."""

from __future__ import annotations

from datetime import date

import database as db
from agents.common.categories import get_trip_date_range


def find_in_progress_trip_link(user_id: int, today: date | None = None) -> str | None:
    """Return the link of the trip whose date range includes today, or None.

    With overlapping trips the one that started first wins."""
    today_iso = (today or date.today()).isoformat()
    best: tuple[str, str] | None = None
    for trip in db.get_published_trips_with_dates(user_id):
        start, end = get_trip_date_range(trip.get("itinerary_data") or {})
        if start and end and start <= today_iso <= end:
            if best is None or start < best[0]:
                best = (start, trip["link"])
    return best[1] if best else None
