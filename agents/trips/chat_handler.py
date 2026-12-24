"""Trip view chat handler: answer questions and edit trips via tool-use."""

from __future__ import annotations

import json
import os
from datetime import date as _date
from datetime import timedelta

import database as db


def view_chat_handler(user_id: int, link: str, message: str, history: list) -> tuple[dict, int]:
    """Answer questions and make edits to a trip via tool-use.

    The LLM can call trip-editing tools (update dates, move/delete/add items)
    as well as answer read-only questions. Any mutations are saved immediately
    and the response includes reload=True so the client refreshes.
    """
    from agents.common.llm import HAIKU, make_llm
    from agents.trips import transfer_handler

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
    if can_edit:
        system_prompt += transfer_handler.trips_prompt_section(user_id, link)

    tools = _build_tools(can_edit)
    _mutated = [False]

    def tool_handler(name: str, inputs: dict) -> str:
        if name == transfer_handler.VIEW_CHAT_TOOL["name"]:
            out, changed = transfer_handler.run_view_chat_tool(
                inputs, itinerary_data, user_id, link
            )
            _mutated[0] = _mutated[0] or changed
            return out
        return _handle_tool(name, inputs, itinerary_data, _mutated)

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

        return {"success": True, "response": reply, "reload": _mutated[0]}, 200
    except Exception:
        return {
            "success": True,
            "response": "Something went wrong. Please try again.",
            "reload": False,
        }, 200


def _build_tools(can_edit: bool) -> list:
    if not can_edit:
        return []
    from agents.trips.transfer_handler import VIEW_CHAT_TOOL

    return [
        VIEW_CHAT_TOOL,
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


def _handle_tool(name: str, inputs: dict, d: dict, _mutated: list) -> str:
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

        for i, day in enumerate(cur_days):
            if not day.get("date"):
                day["date"] = (ts + timedelta(days=i)).isoformat()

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
        return json.dumps({"ok": True, "start_date": d["start_date"], "end_date": d["end_date"]})

    if name == "move_item":
        fi = inputs["from_day_index"]
        fii = inputs["from_item_index"]
        ti = inputs["to_day_index"]
        src = (
            cur_ideas if fi == -1 else (cur_days[fi]["items"] if 0 <= fi < len(cur_days) else None)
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
            cur_ideas if di == -1 else (cur_days[di]["items"] if 0 <= di < len(cur_days) else None)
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
        insert_pos = after_idx + 1
        new_day: dict = {"day_number": insert_pos + 1, "date": new_date, "items": []}
        cur_days.insert(insert_pos, new_day)
        for i in range(insert_pos + 1, len(cur_days)):
            cur_days[i]["day_number"] = i + 1
        d["days"] = cur_days
        cur_end = d.get("end_date", "")
        if not cur_end or new_date > cur_end:
            d["end_date"] = new_date
        _mutated[0] = True
        return json.dumps({"ok": True, "day_number": new_day["day_number"], "date": new_date})

    return json.dumps({"error": f"Unknown tool: {name}"})
