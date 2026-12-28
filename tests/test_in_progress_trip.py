"""Opening the app drops a logged-in user into the trip they are on."""

from datetime import date
from unittest.mock import patch

from agents.trips import in_progress

TODAY = date(2026, 1, 15)


def _trip(link, start, end):
    return {"link": link, "itinerary_data": {"start_date": start, "end_date": end, "days": []}}


def _find(trips):
    with patch.object(in_progress.db, "get_published_trips_with_dates", return_value=trips):
        return in_progress.find_in_progress_trip_link(1, TODAY)


def test_returns_trip_containing_today():
    trips = [
        _trip("past.html", "2025-12-01", "2025-12-10"),
        _trip("now.html", "2026-01-10", "2026-01-20"),
    ]
    assert _find(trips) == "now.html"


def test_boundaries_are_inclusive():
    assert _find([_trip("a.html", "2026-01-15", "2026-01-15")]) == "a.html"


def test_none_when_no_trip_today():
    assert _find([_trip("later.html", "2026-02-01", "2026-02-05")]) is None


def test_overlap_picks_earliest_start():
    trips = [
        _trip("b.html", "2026-01-14", "2026-01-20"),
        _trip("a.html", "2026-01-10", "2026-01-16"),
    ]
    assert _find(trips) == "a.html"


def _home(client, monkeypatch, link):
    monkeypatch.setenv("AUTH_DISABLED", "false")
    with client.session_transaction() as sess:
        sess["user_id"] = 1
    with patch.object(in_progress, "find_in_progress_trip_link", return_value=link):
        return client.get("/")


def test_home_redirects_to_current_trip(client, monkeypatch):
    resp = _home(client, monkeypatch, "now.html")
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/now.html")


def test_home_falls_back_to_trips_list(client, monkeypatch):
    resp = _home(client, monkeypatch, None)
    assert resp.headers["Location"].endswith("/trips.html")


def test_manifest_starts_at_home(client):
    assert client.get("/manifest.json").get_json()["start_url"] == "/"
