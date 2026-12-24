"""Copy or move a single item into another trip, used by the trip view chat and the editor chat."""

from __future__ import annotations

import copy
import json
from datetime import date as _date

import database as db
from agents.trips.handler import _load_trip_with_itinerary, _resolve_day_date

MAX_TRIPS_IN_PROMPT = 30
ACTIONS = ("copy", "move")

IDEAS_PILE = -1

_TARGET_PROPS = {
    "target_trip": {
        "type": "string",
        "description": "Title or link of the destination trip, taken from the 'Your other trips' list.",
    },
    "action": {
        "type": "string",
        "enum": list(ACTIONS),
        "description": "'copy' keeps the item here. 'move' removes it from this trip.",
    },
    "target_date": {
        "type": "string",
        "description": (
            "Optional YYYY-MM-DD. Put the item on that day of the destination trip "
            "(the day is created if missing). Omit to add it to the Ideas pile."
        ),
    },
}

VIEW_CHAT_TOOL = {
    "name": "transfer_item",
    "description": (
        "Copy or move one item from this trip to a different trip the user can edit. "
        "Use when the user asks to copy, move, or send an item to another trip."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "day_index": {
                "type": "integer",
                "description": "Day index (0-based) of the item, or -1 for the ideas pile.",
            },
            "item_index": {"type": "integer", "description": "Item index within the day/ideas."},
            **_TARGET_PROPS,
        },
        "required": ["day_index", "item_index", "target_trip", "action"],
    },
}

EDITOR_CHAT_TOOL = {
    "name": "copy_item_to_trip",
    "description": (
        "Copy or move one existing item from this trip to a different trip the user can edit. "
        "Use when the user asks to copy, move, or send an item to another trip. "
        "Identify the item by its current title."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "find_title": {
                "type": "string",
                "description": "Title of the item (case-insensitive).",
            },
            "day": {
                "type": "integer",
                "description": "Day number, only needed when several items share the title.",
            },
            **_TARGET_PROPS,
        },
        "required": ["find_title", "target_trip", "action"],
    },
}


def list_editable_trips(user_id: int, exclude_link: str = "") -> list[dict]:
    """Trips the user owns or can edit as a collaborator, excluding one trip and archived trips."""
    exclude = _with_html(exclude_link)
    trips = []
    for t in list(db.get_user_trips(user_id)) + list(db.get_shared_trips_for_user(user_id)):
        link = t.get("link") or ""
        if not link or link == exclude or t.get("is_archived"):
            continue
        trips.append({"link": link, "title": t.get("title") or link, "dates": t.get("dates") or ""})
    return trips


def trips_prompt_section(user_id: int, exclude_link: str = "") -> str:
    """System prompt text listing destination trips, so the model can name them."""
    trips = list_editable_trips(user_id, exclude_link)[:MAX_TRIPS_IN_PROMPT]
    if not trips:
        return ""
    lines = [
        f"  - {t['title']} (link: {t['link']}){' ' + t['dates'] if t['dates'] else ''}"
        for t in trips
    ]
    return "\n\nYour other trips (valid targets for copying or moving an item):\n" + "\n".join(
        lines
    )


def _with_html(link: str) -> str:
    return link if not link or link.endswith(".html") else link + ".html"


def _resolve_target(user_id: int, ref: str, exclude_link: str) -> tuple[dict | None, str]:
    """Match a trip by link or title. Returns (trip, error_message)."""
    ref = (ref or "").strip()
    if not ref:
        return None, "Tell me which trip to send it to."
    trips = list_editable_trips(user_id, exclude_link)

    stem = _with_html(ref).casefold()
    for t in trips:
        if t["link"].casefold() == stem:
            return t, ""

    wanted = ref.casefold()
    exact = [t for t in trips if t["title"].casefold() == wanted]
    matches = exact or [t for t in trips if wanted in t["title"].casefold()]
    if len(matches) == 1:
        return matches[0], ""
    if len(matches) > 1:
        names = ", ".join(f'"{t["title"]}"' for t in matches[:5])
        return None, f'More than one trip matches "{ref}": {names}. Which one do you mean?'
    return None, f'I could not find a trip called "{ref}" that you can edit.'


def _place_item(data: dict, item: dict, target_date: str) -> tuple[str, str]:
    """Add item to the Ideas pile or onto a day. Returns (placement label, error)."""
    if not target_date:
        data.setdefault("ideas", []).append(item)
        return "the Ideas pile", ""

    try:
        _date.fromisoformat(target_date)
    except ValueError:
        return "", "Give the day as a date like 2027-02-20."

    days = data.setdefault("days", [])
    start = data.get("start_date")
    resolved = [_resolve_day_date(day, start, i) for i, day in enumerate(days)]
    if any(r is None for r in resolved):
        return "", "That trip's days have no dates, so I cannot place the item on a day."

    for i, day in enumerate(days):
        if resolved[i] == target_date:
            day.setdefault("items", []).append(item)
            return f"day {day.get('day_number', i + 1)} ({target_date})", ""

    for day, day_date in zip(days, resolved, strict=True):
        day["date"] = day_date
    days.append({"date": target_date, "items": [item]})
    days.sort(key=lambda d: d["date"])
    for n, day in enumerate(days, 1):
        day["day_number"] = n
    return f"a new day on {target_date}", ""


def add_item_to_other_trip(
    actor_id: int, target_ref: str, item: dict, target_date: str = "", exclude_link: str = ""
) -> tuple[dict, int]:
    """Save a copy of item into another trip the actor can edit."""
    target, error = _resolve_target(actor_id, target_ref, exclude_link)
    if target is None:
        return {"error": error}, 404

    link = target["link"]
    if not db.can_user_edit_trip(link, actor_id):
        return {"error": f'You do not have edit access to "{target["title"]}".'}, 403
    owner_id = db.get_trip_owner(link)
    trip, data = _load_trip_with_itinerary(owner_id, link)
    if not trip:
        return {"error": f'I could not open "{target["title"]}".'}, 404

    placed, error = _place_item(data, copy.deepcopy(item), (target_date or "").strip())
    if error:
        return {"error": error}, 400

    if not db.update_trip_itinerary_data(owner_id, link, data, saved_by=actor_id):
        return {"error": f'I could not save the change to "{target["title"]}".'}, 500

    from agents.create.handler import _generate_trip_html, _trigger_map_regen

    if target_date:
        _trigger_map_regen(owner_id, link, data)
    if not trip.get("is_draft", True):
        trip["itinerary_data"] = data
        _generate_trip_html(trip, link)
    return {"ok": True, "title": target["title"], "link": link, "placed": placed}, 200


def _summary(action: str, item_title: str, result: dict) -> str:
    verb = "Moved" if action == "move" else "Copied"
    return f'{verb} "{item_title}" to {result["title"]} ({result["placed"]}).'


def run_view_chat_tool(inputs: dict, data: dict, actor_id: int, link: str) -> tuple[str, bool]:
    """Handle the view chat tool. Mutates `data` in place when moving.

    Returns (json string for the model, whether `data` changed).
    """
    action = inputs.get("action")
    if action not in ACTIONS:
        return json.dumps({"error": "action must be 'copy' or 'move'"}), False

    day_index, item_index = inputs.get("day_index"), inputs.get("item_index")
    days = data.get("days", [])
    if day_index == IDEAS_PILE:
        source = data.get("ideas", [])
    elif isinstance(day_index, int) and 0 <= day_index < len(days):
        source = days[day_index].get("items", [])
    else:
        return json.dumps({"error": "Invalid day_index"}), False
    if not isinstance(item_index, int) or not 0 <= item_index < len(source):
        return json.dumps({"error": "Invalid item_index"}), False

    item = source[item_index]
    result, status = add_item_to_other_trip(
        actor_id, inputs.get("target_trip", ""), item, inputs.get("target_date", ""), link
    )
    if status != 200:
        return json.dumps({"error": result["error"]}), False

    if action == "move":
        source.pop(item_index)
    return json.dumps({"ok": True, "message": _summary(action, item.get("title", ""), result)}), (
        action == "move"
    )


def _find_editor_item(
    trip_context: dict, title: str, day: int | None
) -> tuple[dict | None, int | None, str]:
    """Locate an item in the editor's trip_context. Returns (item, day_number, error)."""
    wanted = (title or "").strip().casefold()
    found = []
    for d in trip_context.get("days", []):
        if day is not None and d.get("day_number") != day:
            continue
        for item in d.get("items", []):
            if (item.get("title") or "").strip().casefold() == wanted:
                found.append((item, d.get("day_number")))
    if day is None:
        for item in trip_context.get("ideas", []):
            if (item.get("title") or "").strip().casefold() == wanted:
                found.append((item, None))
    if not found:
        return None, None, f'I could not find "{title}" in this trip.'
    if len(found) > 1:
        return None, None, f'"{title}" appears more than once in this trip. Which day is it on?'
    return found[0][0], found[0][1], ""


def run_editor_chat_tool(
    inputs: dict, trip_context: dict, actor_id: int, link: str
) -> tuple[str, dict | None]:
    """Handle the editor chat tool.

    Returns (message for the user, delete entry for the client when moving).
    """
    action = inputs.get("action")
    if action not in ACTIONS:
        return "Tell me whether to copy or move it.", None
    if not link:
        return "Save the trip first, then I can send items to another trip.", None

    item, day_number, error = _find_editor_item(
        trip_context, inputs.get("find_title", ""), inputs.get("day")
    )
    if item is None:
        return error, None

    result, status = add_item_to_other_trip(
        actor_id, inputs.get("target_trip", ""), item, inputs.get("target_date", ""), link
    )
    if status != 200:
        return result["error"], None

    delete_entry = None
    if action == "move":
        delete_entry = {"title": item.get("title", "")}
        if day_number is not None:
            delete_entry["day"] = day_number
    return _summary(action, item.get("title", ""), result), delete_entry
