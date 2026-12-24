"""Items inside a day are kept in chronological order."""

import json
import uuid

import pytest

import database as db
from database.connection import USE_POSTGRES, get_db
from database.itinerary_order import sort_days_by_time

OWNER_ID = 1


def _titles(data, day=0):
    return [i["title"] for i in data["days"][day]["items"]]


def _unsorted():
    return {
        "days": [
            {
                "day_number": 1,
                "date": "2027-01-29",
                "items": [
                    {"title": "Evening flight", "time": "20:35"},
                    {"title": "Notes only"},
                    {"title": "Afternoon flight", "time": "15:25"},
                ],
            }
        ],
        "ideas": [],
    }


def test_timed_items_sort_before_untimed():
    data = _unsorted()
    sort_days_by_time(data)
    assert _titles(data) == ["Afternoon flight", "Evening flight", "Notes only"]


def test_unpadded_hours_sort_numerically():
    data = {"days": [{"items": [{"title": "b", "time": "10:00"}, {"title": "a", "time": "9:30"}]}]}
    sort_days_by_time(data)
    assert _titles(data) == ["a", "b"]


def test_ties_and_untimed_keep_their_order():
    data = {
        "days": [
            {
                "items": [
                    {"title": "x"},
                    {"title": "t1", "time": "08:00"},
                    {"title": "y"},
                    {"title": "t2", "time": "08:00"},
                ]
            }
        ]
    }
    sort_days_by_time(data)
    assert _titles(data) == ["t1", "t2", "x", "y"]


@pytest.mark.parametrize("bad", ["", None, "noon", "25", 5])
def test_unparseable_times_count_as_untimed(bad):
    data = {"days": [{"items": [{"title": "bad", "time": bad}, {"title": "ok", "time": "07:00"}]}]}
    sort_days_by_time(data)
    assert _titles(data) == ["ok", "bad"]


@pytest.mark.parametrize(
    "data", [None, {}, {"days": None}, {"days": [{}]}, {"days": [{"items": None}]}]
)
def test_missing_structure_is_ignored(data):
    sort_days_by_time(data)


@pytest.fixture
def link(app):
    value = f"order_test_{uuid.uuid4().hex[:8]}.html"
    yield value
    db.delete_trip(OWNER_ID, value)


def _store_raw(link, data):
    sql = "UPDATE trips SET itinerary_data = %s WHERE link = %s"
    if not USE_POSTGRES:
        sql = sql.replace("%s", "?")
    with get_db() as conn:
        conn.cursor().execute(sql, (json.dumps(data), link))


def test_add_trip_stores_items_in_time_order(link):
    db.add_trip(OWNER_ID, {"title": "Time Order Trip", "link": link}, _unsorted())
    assert _titles(db.get_trip_by_link(OWNER_ID, link)["itinerary_data"])[0] == "Afternoon flight"


def test_saving_an_itinerary_stores_items_in_time_order(link):
    db.add_trip(OWNER_ID, {"title": "Time Order Trip", "link": link}, {"days": [], "ideas": []})
    assert db.update_trip_itinerary_data(OWNER_ID, link, _unsorted())
    assert _titles(db.get_trip_by_link(OWNER_ID, link)["itinerary_data"]) == [
        "Afternoon flight",
        "Evening flight",
        "Notes only",
    ]


def test_trips_saved_out_of_order_before_this_fix_load_in_order(client, link):
    db.add_trip(OWNER_ID, {"title": "Time Order Trip", "link": link}, {"days": [], "ideas": []})
    _store_raw(link, _unsorted())

    body = client.get(f"/api/trips/{link}/data").get_json()
    assert _titles(body["trip"]["itinerary_data"]) == [
        "Afternoon flight",
        "Evening flight",
        "Notes only",
    ]
