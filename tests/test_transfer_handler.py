"""Copy or move a single item to another trip, from the view chat and the editor chat."""

import json
import uuid

import pytest

import database as db
from agents.trips import transfer_handler as th

OWNER_ID = 1
STRANGER_ID = 999999


def _item(title, **extra):
    return {"title": title, "category": "meal", **extra}


@pytest.fixture
def trips(app, monkeypatch):
    calls = {"regen": [], "html": []}
    monkeypatch.setattr(
        "agents.create.handler._trigger_map_regen", lambda *a, **k: calls["regen"].append(a)
    )
    monkeypatch.setattr(
        "agents.create.handler._generate_trip_html", lambda *a, **k: calls["html"].append(a)
    )

    suffix = uuid.uuid4().hex[:8]
    source = f"xfer_src_{suffix}.html"
    target = f"xfer_tgt_{suffix}.html"
    spare = f"xfer_spare_{suffix}.html"
    source_data = {
        "start_date": "2027-02-19",
        "end_date": "2027-02-21",
        "days": [
            {"day_number": 1, "date": "2027-02-19", "items": [_item("Falafel Lunch")]},
            {"day_number": 2, "date": "2027-02-21", "items": [_item("Beach Day")]},
        ],
        "ideas": [_item("Old Port Walk")],
    }
    target_data = {
        "start_date": "2027-03-01",
        "end_date": "2027-03-02",
        "days": [
            {"day_number": 1, "date": "2027-03-01", "items": [_item("Arrival Dinner")]},
            {"day_number": 2, "date": "2027-03-02", "items": []},
        ],
        "ideas": [],
    }
    db.add_trip(OWNER_ID, {"title": "Xfer Source Trip", "link": source}, source_data)
    db.add_trip(OWNER_ID, {"title": "Xfer Target Trip", "link": target}, target_data)
    db.add_trip(OWNER_ID, {"title": "Xfer Spare Trip", "link": spare}, {"days": [], "ideas": []})
    yield {"source": source, "target": target, "spare": spare, "calls": calls}
    for link in (source, target, spare):
        db.delete_trip(OWNER_ID, link)


def _data(link):
    trip = db.get_trip_by_link(OWNER_ID, link)
    data = trip["itinerary_data"]
    return json.loads(data) if isinstance(data, str) else data


def test_copy_to_ideas_pile(trips):
    result, status = th.add_item_to_other_trip(
        OWNER_ID, "Xfer Target Trip", _item("Falafel Lunch"), "", trips["source"]
    )
    assert status == 200
    assert result["placed"] == "the Ideas pile"
    assert [i["title"] for i in _data(trips["target"])["ideas"]] == ["Falafel Lunch"]


def test_target_matched_by_link_and_partial_title(trips):
    for ref in (trips["target"], trips["target"].removesuffix(".html"), "target"):
        _, status = th.add_item_to_other_trip(OWNER_ID, ref, _item("X"), "", trips["source"])
        assert status == 200


def test_ambiguous_title_asks_which_trip(trips):
    result, status = th.add_item_to_other_trip(OWNER_ID, "Xfer", _item("X"), "", trips["source"])
    assert status == 404
    assert "More than one trip" in result["error"]


def test_unknown_trip_is_a_readable_error(trips):
    result, status = th.add_item_to_other_trip(
        OWNER_ID, "Atlantis", _item("X"), "", trips["source"]
    )
    assert status == 404
    assert "Atlantis" in result["error"]


def test_source_trip_is_not_a_valid_target(trips):
    result, status = th.add_item_to_other_trip(
        OWNER_ID, "Xfer Source Trip", _item("X"), "", trips["source"]
    )
    assert status == 404


def test_other_users_trips_are_not_reachable(trips):
    _, status = th.add_item_to_other_trip(STRANGER_ID, "Xfer Target Trip", _item("X"))
    assert status == 404
    assert _data(trips["target"])["ideas"] == []


def test_item_goes_onto_existing_day(trips):
    result, status = th.add_item_to_other_trip(
        OWNER_ID, "Xfer Target Trip", _item("Museum"), "2027-03-02", trips["source"]
    )
    assert status == 200
    assert result["placed"] == "day 2 (2027-03-02)"
    data = _data(trips["target"])
    assert [i["title"] for i in data["days"][1]["items"]] == ["Museum"]
    assert trips["calls"]["regen"]


def test_missing_day_is_created_in_order_and_renumbered(trips):
    th.add_item_to_other_trip(
        OWNER_ID, "Xfer Target Trip", _item("Camping"), "2027-02-28", trips["source"]
    )
    data = _data(trips["target"])
    assert [d["date"] for d in data["days"]] == ["2027-02-28", "2027-03-01", "2027-03-02"]
    assert [d["day_number"] for d in data["days"]] == [1, 2, 3]
    assert data["days"][0]["items"][0]["title"] == "Camping"
    assert data["start_date"] == "2027-02-28"


def test_bad_date_is_a_readable_error(trips):
    result, status = th.add_item_to_other_trip(
        OWNER_ID, "Xfer Target Trip", _item("X"), "next friday", trips["source"]
    )
    assert status == 400
    assert "2027-02-20" in result["error"]


def test_dateless_target_cannot_take_a_day_placement(trips):
    result, status = th.add_item_to_other_trip(
        OWNER_ID, "Xfer Spare Trip", _item("X"), "2027-03-01", trips["source"]
    )
    assert status == 200  # an empty trip has no days to conflict with
    db.update_trip_itinerary_data(
        OWNER_ID,
        trips["spare"],
        {"days": [{"day_number": 1, "items": []}], "ideas": []},
    )
    result, status = th.add_item_to_other_trip(
        OWNER_ID, "Xfer Spare Trip", _item("Y"), "2027-03-01", trips["source"]
    )
    assert status == 400
    assert "no dates" in result["error"]


def test_copied_item_is_independent_of_the_source(trips):
    source_item = _item("Falafel Lunch", notes="original")
    th.add_item_to_other_trip(OWNER_ID, "Xfer Target Trip", source_item, "", trips["source"])
    source_item["notes"] = "changed"
    assert _data(trips["target"])["ideas"][0]["notes"] == "original"


def test_prompt_section_lists_other_trips_only(trips):
    text = th.trips_prompt_section(OWNER_ID, trips["source"])
    assert "Xfer Target Trip" in text
    assert "Xfer Spare Trip" in text
    assert "Xfer Source Trip" not in text


def test_view_chat_copy_leaves_source_alone(trips):
    data = _data(trips["source"])
    out, changed = th.run_view_chat_tool(
        {"day_index": 0, "item_index": 0, "target_trip": "Xfer Target Trip", "action": "copy"},
        data,
        OWNER_ID,
        trips["source"],
    )
    assert json.loads(out)["ok"] is True
    assert changed is False
    assert data["days"][0]["items"][0]["title"] == "Falafel Lunch"


def test_view_chat_move_removes_item_from_in_memory_source(trips):
    data = _data(trips["source"])
    out, changed = th.run_view_chat_tool(
        {"day_index": -1, "item_index": 0, "target_trip": "Xfer Target Trip", "action": "move"},
        data,
        OWNER_ID,
        trips["source"],
    )
    assert changed is True
    assert data["ideas"] == []
    assert "Moved" in json.loads(out)["message"]
    assert _data(trips["target"])["ideas"][0]["title"] == "Old Port Walk"


def test_view_chat_failed_move_keeps_the_item(trips):
    data = _data(trips["source"])
    out, changed = th.run_view_chat_tool(
        {"day_index": -1, "item_index": 0, "target_trip": "Atlantis", "action": "move"},
        data,
        OWNER_ID,
        trips["source"],
    )
    assert changed is False
    assert "error" in json.loads(out)
    assert len(data["ideas"]) == 1


@pytest.mark.parametrize(
    "inputs",
    [
        {"day_index": 9, "item_index": 0},
        {"day_index": 0, "item_index": 9},
        {"day_index": 0, "item_index": 0, "action": "teleport"},
    ],
)
def test_view_chat_rejects_bad_inputs(trips, inputs):
    inputs = {"target_trip": "Xfer Target Trip", "action": "copy", **inputs}
    out, changed = th.run_view_chat_tool(inputs, _data(trips["source"]), OWNER_ID, trips["source"])
    assert changed is False
    assert "error" in json.loads(out)


def _context(trips):
    data = _data(trips["source"])
    return {"link": trips["source"], "days": data["days"], "ideas": data["ideas"]}


def test_editor_chat_copy_by_title(trips):
    msg, delete = th.run_editor_chat_tool(
        {"find_title": "beach day", "target_trip": "Xfer Target Trip", "action": "copy"},
        _context(trips),
        OWNER_ID,
        trips["source"],
    )
    assert msg.startswith('Copied "Beach Day"')
    assert delete is None
    assert _data(trips["target"])["ideas"][0]["title"] == "Beach Day"


def test_editor_chat_move_asks_client_to_delete(trips):
    msg, delete = th.run_editor_chat_tool(
        {"find_title": "Beach Day", "target_trip": "Xfer Target Trip", "action": "move"},
        _context(trips),
        OWNER_ID,
        trips["source"],
    )
    assert msg.startswith('Moved "Beach Day"')
    assert delete == {"title": "Beach Day", "day": 2}


def test_editor_chat_idea_move_has_no_day(trips):
    _, delete = th.run_editor_chat_tool(
        {"find_title": "Old Port Walk", "target_trip": "Xfer Target Trip", "action": "move"},
        _context(trips),
        OWNER_ID,
        trips["source"],
    )
    assert delete == {"title": "Old Port Walk"}


def test_editor_chat_duplicate_titles_ask_which_day(trips):
    ctx = _context(trips)
    ctx["days"][1]["items"].append(_item("Falafel Lunch"))
    msg, delete = th.run_editor_chat_tool(
        {"find_title": "Falafel Lunch", "target_trip": "Xfer Target Trip", "action": "move"},
        ctx,
        OWNER_ID,
        trips["source"],
    )
    assert "Which day" in msg
    assert delete is None
    msg, delete = th.run_editor_chat_tool(
        {
            "find_title": "Falafel Lunch",
            "day": 2,
            "target_trip": "Xfer Target Trip",
            "action": "move",
        },
        ctx,
        OWNER_ID,
        trips["source"],
    )
    assert delete == {"title": "Falafel Lunch", "day": 2}


def test_editor_chat_unknown_item_and_unsaved_trip(trips):
    msg, delete = th.run_editor_chat_tool(
        {"find_title": "Nope", "target_trip": "Xfer Target Trip", "action": "copy"},
        _context(trips),
        OWNER_ID,
        trips["source"],
    )
    assert "could not find" in msg and delete is None
    msg, _ = th.run_editor_chat_tool(
        {"find_title": "Beach Day", "target_trip": "Xfer Target Trip", "action": "copy"},
        _context(trips),
        OWNER_ID,
        "",
    )
    assert "Save the trip first" in msg


def test_editor_chat_failed_move_does_not_delete_from_client(trips):
    msg, delete = th.run_editor_chat_tool(
        {"find_title": "Beach Day", "target_trip": "Atlantis", "action": "move"},
        _context(trips),
        OWNER_ID,
        trips["source"],
    )
    assert "Atlantis" in msg
    assert delete is None


def test_view_chat_registers_transfer_tool_for_editors_only():
    from agents.trips.chat_handler import _build_tools

    assert th.VIEW_CHAT_TOOL["name"] in [t["name"] for t in _build_tools(True)]
    assert _build_tools(False) == []
