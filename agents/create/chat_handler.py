"""LLM chat handler for venue recommendations and trip building."""

from __future__ import annotations

import os
from typing import Any

import database as db
from agents.common.llm import SONNET, make_llm
from agents.create.assets_handler import get_assets_context_for_chat
from agents.create.chat_prompt import (
    _build_venue_chat_prompt,
    _clean_response_text,
    _parse_add_items,  # noqa: F401 - imported for callers that may use it directly
    _parse_suggested_items,
)
from agents.create.web_utils import fetch_webpage_for_chat
from agents.trips import transfer_handler

TOOL_APPLIED_RESULT = "Recorded."


def _load_curated_venues() -> list[dict]:
    """Load curated venues from database for cross-referencing."""
    try:
        venues = db.get_all_venues()
        return venues if venues else []
    except Exception as e:
        print(f"Error loading curated venues: {e}")
        return []


def _cross_reference_curated(name: str, venues: list[dict]) -> dict | None:
    """Check if a venue name exists in the curated database."""
    name_lower = name.lower().strip()
    for v in venues:
        if v.get("name", "").lower() == name_lower:
            return v
        if name_lower in v.get("name", "").lower() or v.get("name", "").lower() in name_lower:
            return v
    return None


def create_chat_handler(user_id: int, data: dict[str, Any]) -> dict[str, Any]:
    """Handle LLM chat for venue recommendations.

    Supports:
    - Curated venue database cross-referencing
    - Web page fetching for external lists (Eater, etc.)
    - Source tagging (CURATED vs AI_PICK)
    """
    message = data.get("message", "").strip()
    if not message:
        return {"error": "No message provided"}, 400

    history = data.get("history", [])
    trip_context = data.get("trip_context", {})

    curated_venues = _load_curated_venues()

    # Load user style rules so the chat follows the same writing style as writeups
    style_rules = None
    try:
        profile = db.get_user_profile(user_id) or {}
        style_profile = profile.get("style_profile")
        if style_profile and style_profile.get("rules"):
            style_rules = style_profile["rules"]
    except Exception:
        pass

    # Enforce per-user daily token budget before hitting the API
    daily_limit = int(os.environ.get("DAILY_TOKEN_LIMIT", "150000"))
    usage = db.get_daily_usage(user_id)
    if usage["total_tokens"] >= daily_limit:
        return {
            "error": "Daily usage limit reached. Try again tomorrow.",
            "limit_exceeded": True,
        }, 429

    system_prompt = _build_venue_chat_prompt(trip_context, curated_venues, style_rules=style_rules)

    # Append extracted text from uploaded source files so the assistant can
    # answer questions about the original documents (e.g. a PDF itinerary).
    trip_link = trip_context.get("link")
    if trip_link:
        try:
            assets_context = get_assets_context_for_chat(trip_link)
            if assets_context:
                system_prompt += "\n\n## Source documents uploaded by the user\n" + assets_context
        except Exception as _ace:
            print(f"[chat] Warning: could not load assets context: {_ace}")

    if trip_link:
        system_prompt += transfer_handler.trips_prompt_section(user_id, trip_link)

    messages = []
    for msg in history[-10:]:
        content = msg.get("content", "").strip()
        if content:
            messages.append({"role": msg.get("role", "user"), "content": content})
    messages.append({"role": "user", "content": message})

    tools = [
        transfer_handler.EDITOR_CHAT_TOOL,
        {
            "name": "edit_itinerary_item",
            "description": "Edit an existing item already in the user's itinerary or ideas pile. Use this when the user wants to change the notes, title, category, time, location, or day of an existing item, or move it between days/ideas pile. Identify the item by its current title.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "edits": {
                        "type": "array",
                        "description": "List of edits to apply",
                        "items": {
                            "type": "object",
                            "properties": {
                                "find_title": {
                                    "type": "string",
                                    "description": "The current title of the item to find (case-insensitive match)",
                                },
                                "title": {
                                    "type": "string",
                                    "description": "New title (omit to keep existing)",
                                },
                                "notes": {
                                    "type": "string",
                                    "description": "New notes text (omit to keep existing)",
                                },
                                "category": {
                                    "type": "string",
                                    "enum": [
                                        "flight",
                                        "meal",
                                        "hotel",
                                        "activity",
                                        "attraction",
                                        "transport",
                                        "other",
                                    ],
                                    "description": "New category (omit to keep existing)",
                                },
                                "time": {
                                    "type": "string",
                                    "description": "New time in 24-hour format like '14:30' (omit to keep existing, empty string to clear)",
                                },
                                "location": {
                                    "type": "string",
                                    "description": "New location (omit to keep existing)",
                                },
                                "website": {
                                    "type": "string",
                                    "description": "New website URL (omit to keep existing)",
                                },
                                "day": {
                                    "type": "integer",
                                    "description": "Move item to this day number. Use 0 or omit to move to ideas pile. Omit entirely to keep in current location.",
                                },
                            },
                            "required": ["find_title"],
                        },
                    }
                },
                "required": ["edits"],
            },
        },
        {
            "name": "add_to_itinerary",
            "description": "Add one or more items to the user's trip itinerary. Use this tool whenever the user asks to add, include, schedule, book, or plan something for their trip.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "items": {
                        "type": "array",
                        "description": "List of items to add to the trip",
                        "items": {
                            "type": "object",
                            "properties": {
                                "title": {
                                    "type": "string",
                                    "description": "Name of the place or activity",
                                },
                                "category": {
                                    "type": "string",
                                    "enum": [
                                        "flight",
                                        "meal",
                                        "hotel",
                                        "activity",
                                        "attraction",
                                        "transport",
                                        "other",
                                    ],
                                    "description": "Type of item",
                                },
                                "location": {
                                    "type": "string",
                                    "description": "City/address. For FLIGHTS: use IATA airport code only (e.g. 'BIH', 'LAX') - do NOT expand to city names",
                                },
                                "notes": {
                                    "type": "string",
                                    "description": "Additional details about the item",
                                },
                                "day": {
                                    "type": "integer",
                                    "description": "Day number to add to (1, 2, 3...). Omit to add to Ideas pile.",
                                },
                                "time": {
                                    "type": "string",
                                    "description": "Time in 24-hour format like '14:30' (optional)",
                                },
                                "website": {
                                    "type": "string",
                                    "description": "Official website URL for the place (e.g., https://example.com)",
                                },
                                "source": {
                                    "type": "string",
                                    "enum": ["CURATED", "AI_PICK"],
                                    "description": "CURATED if from the venue database, AI_PICK if a new recommendation",
                                },
                            },
                            "required": ["title", "category"],
                        },
                    }
                },
                "required": ["items"],
            },
        },
        {
            "name": "delete_itinerary_item",
            "description": "Delete one or more items from the user's itinerary or ideas pile. Use this when the user says 'delete', 'remove', or 'get rid of' an existing item.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "items": {
                        "type": "array",
                        "description": "List of items to delete",
                        "items": {
                            "type": "object",
                            "properties": {
                                "title": {
                                    "type": "string",
                                    "description": "Title of the item to delete (case-insensitive match)",
                                },
                                "day": {
                                    "type": "integer",
                                    "description": "Day number to narrow the match when multiple items share the same title (e.g. Mariners Game on day 7 vs day 8). Omit to delete all matching items.",
                                },
                            },
                            "required": ["title"],
                        },
                    }
                },
                "required": ["items"],
            },
        },
        {
            "name": "fetch_web_page",
            "description": "Fetch a web page to extract venue recommendations. Use this when users mention external lists like Eater, Infatuation, blog posts, or provide URLs.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "url": {
                        "type": "string",
                        "description": "The URL to fetch. For 'Eater 38 Rome', try 'https://www.eater.com/maps/best-restaurants-rome'",
                    }
                },
                "required": ["url"],
            },
        },
        {
            "name": "generate_writeup",
            "description": "Generate a narrative write-up for this trip in the user's writing style. Use when the user asks to 'write a narrative', 'generate a write-up', 'write it up', 'create a 36 hours style article', etc. Optionally filtered by a directive.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "directive": {
                        "type": "string",
                        "description": "Optional filter: 'Lima only', 'food only', 'hiking activities'. Leave empty to include everything.",
                    }
                },
                "required": [],
            },
        },
        {
            "name": "create_personalized_rec",
            "description": "Create a shareable personalized recommendation page filtered from this trip. Use when the user wants to share a subset of the trip with someone, e.g. 'make a rec for just Lima', 'create a restaurant-only rec', 'share only the hiking activities with Sarah'. Returns a shareable link.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "directive": {
                        "type": "string",
                        "description": "Plain English description of what to include. Examples: 'Lima restaurants and hotels', 'outdoor activities only', 'just the Cusco section'.",
                    }
                },
                "required": ["directive"],
            },
        },
    ]

    try:
        llm = make_llm(model=SONNET, max_tokens=2048)

        max_iterations = 3
        web_fetch_context = None
        add_items = []
        edit_items = []
        delete_items = []
        response_text = ""

        for _iteration in range(max_iterations):
            response = llm.call_api(
                system_prompt=system_prompt,
                messages=messages,
                tools=tools,
                return_full_response=True,
            )

            fetch_blocks = []
            tool_use_ids = []

            for block in response.content:
                if block.type == "text":
                    response_text = block.text
                elif block.type == "tool_use":
                    tool_use_ids.append(block.id)
                    if block.name == "edit_itinerary_item":
                        tool_input = block.input
                        if "edits" in tool_input:
                            edit_items.extend(tool_input["edits"])
                            for edit in tool_input["edits"]:
                                print(
                                    f"[CREATE CHAT] Tool edit_item: find_title='{edit.get('find_title')}'"
                                )
                    elif block.name == "delete_itinerary_item":
                        tool_input = block.input
                        if "items" in tool_input:
                            delete_items.extend(tool_input["items"])
                            for d in tool_input["items"]:
                                print(
                                    f"[CREATE CHAT] Tool delete_item: title='{d.get('title')}' day={d.get('day')}"
                                )
                    elif block.name == "add_to_itinerary":
                        tool_input = block.input
                        if "items" in tool_input:
                            add_items.extend(tool_input["items"])
                            for item in tool_input["items"]:
                                print(
                                    f"[CREATE CHAT] Tool add_items: title='{item.get('title')}', category='{item.get('category')}', location='{item.get('location')}'"
                                )
                    elif block.name == transfer_handler.EDITOR_CHAT_TOOL["name"]:
                        response_text, delete_entry = transfer_handler.run_editor_chat_tool(
                            block.input, trip_context, user_id, trip_context.get("link", "")
                        )
                        if delete_entry:
                            delete_items.append(delete_entry)
                    elif block.name == "generate_writeup":
                        directive = block.input.get("directive", "")
                        link_val = trip_context.get("link", "")
                        if link_val:
                            from agents.trips.handler import generate_writeup_for_trip

                            wu_result, wu_status = generate_writeup_for_trip(
                                user_id, link_val, directive=directive
                            )
                            if wu_status == 200:
                                response_text = "Write-up generated. Switch to the Write-up tab to see and copy it."
                            else:
                                response_text = f"Could not generate write-up: {wu_result.get('error', 'unknown error')}"
                        else:
                            response_text = "Save the trip first, then I can generate a write-up."
                    elif block.name == "create_personalized_rec":
                        directive = block.input.get("directive", "")
                        print(
                            f"[CREATE CHAT] Tool create_personalized_rec: directive='{directive}'"
                        )
                        from agents.trips.personalized_rec_handler import (
                            create_personalized_rec_handler,
                        )

                        link_val = trip_context.get("link", "")
                        if link_val:
                            rec_result, rec_status = create_personalized_rec_handler(
                                user_id, link_val, directive
                            )
                            if rec_status == 200:
                                rec_url = rec_result.get("url", "")
                                count = rec_result.get("count", 0)
                                response_text = (
                                    f"Done! I created a personalized rec with {count} items. "
                                    f"Share this link: [{rec_url}]({rec_url})"
                                )
                            else:
                                response_text = f"Could not create rec: {rec_result.get('error', 'unknown error')}"
                        else:
                            response_text = "Save the trip first, then I can create a rec."
                    elif block.name == "fetch_web_page":
                        fetch_blocks.append(block)

            if fetch_blocks:
                results_by_id = {}
                for fetch_block in fetch_blocks:
                    url = fetch_block.input.get("url", "")
                    print(f"[CREATE CHAT] Fetching web page: {url}")
                    fetch_result = fetch_webpage_for_chat(url)
                    if fetch_result["success"]:
                        web_fetch_context = {"url": url, "title": fetch_result.get("title", url)}
                        results_by_id[fetch_block.id] = (
                            f"Successfully fetched page: {fetch_result['title']}\n\n"
                            f"Content:\n{fetch_result['text']}"
                        )
                    else:
                        results_by_id[fetch_block.id] = (
                            f"Failed to fetch page: {fetch_result.get('error', 'Unknown error')}"
                        )

                # The API rejects the next call unless every tool_use id in the
                # assistant message has a tool_result, not only the fetch ones.
                messages.append({"role": "assistant", "content": response.content})
                messages.append(
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": tool_id,
                                "content": results_by_id.get(tool_id, TOOL_APPLIED_RESULT),
                            }
                            for tool_id in tool_use_ids
                        ],
                    }
                )
                continue

            break

        try:
            db.log_token_usage(
                user_id,
                getattr(response.usage, "input_tokens", 0),
                getattr(response.usage, "output_tokens", 0),
            )
        except Exception as _te:
            print(f"[chat] Warning: could not log token usage: {_te}")

        display_text = _clean_response_text(response_text)
        suggested_items = _parse_suggested_items(
            display_text, curated_venues, web_fetch_context, _cross_reference_curated
        )

        for item in add_items:
            if "source" not in item:
                curated_match = _cross_reference_curated(item.get("title", ""), curated_venues)
                item["source"] = "CURATED" if curated_match else "AI_PICK"
            if web_fetch_context and not item.get("collection"):
                item["collection"] = web_fetch_context.get("title", "")[:50]

        print(f"[CREATE CHAT] Response text length: {len(display_text)}")
        print(f"[CREATE CHAT] Parsed suggested items: {len(suggested_items)}")
        for i, item in enumerate(suggested_items[:5]):
            source = item.get("source", "NONE")
            print(f"[CREATE CHAT] Item {i + 1}: {item.get('title', 'NO TITLE')} - source={source}")

        return {
            "success": True,
            "response": display_text,
            "suggested_items": suggested_items,
            "add_items": add_items,
            "edit_items": edit_items,
            "delete_items": delete_items,
        }, 200

    except Exception as e:
        print(f"Create chat error: {e}")
        import traceback

        traceback.print_exc()
        return {
            "success": True,
            "response": "Sorry, something went wrong on my side. Please try again.",
        }, 200
