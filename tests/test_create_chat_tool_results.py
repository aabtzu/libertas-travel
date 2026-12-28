"""Editor chat: every tool_use block must get a tool_result on the follow-up call."""

from types import SimpleNamespace
from unittest.mock import patch

from agents.create import chat_handler


def _tool(id_, name, inp):
    return SimpleNamespace(type="tool_use", id=id_, name=name, input=inp)


def _response(blocks):
    return SimpleNamespace(content=blocks, usage=SimpleNamespace(input_tokens=1, output_tokens=1))


class _FakeLLM:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def call_api(self, **kwargs):
        self.calls.append([dict(m) for m in kwargs["messages"]])
        return self.responses.pop(0)


def _run(responses):
    llm = _FakeLLM(responses)
    fetch = {"success": True, "title": "Page", "text": "body"}
    with (
        patch.object(chat_handler, "make_llm", return_value=llm),
        patch.object(chat_handler, "fetch_webpage_for_chat", return_value=fetch),
        patch.object(chat_handler, "_load_curated_venues", return_value=[]),
    ):
        result, status = chat_handler.create_chat_handler(
            1, {"message": "get websites", "history": [], "trip_context": {}}
        )
    return llm, result, status


def test_parallel_fetches_each_get_a_result():
    first = _response(
        [
            _tool("t1", "fetch_web_page", {"url": "https://a.example"}),
            _tool("t2", "fetch_web_page", {"url": "https://b.example"}),
        ]
    )
    second = _response([SimpleNamespace(type="text", text="Done")])
    llm, result, status = _run([first, second])
    assert status == 200 and result["success"]
    results = llm.calls[1][-1]["content"]
    assert [r["tool_use_id"] for r in results] == ["t1", "t2"]


def test_fetch_plus_edit_gets_result_for_both_and_keeps_edit():
    edit = {"find_title": "X", "website": "https://x.example"}
    first = _response(
        [
            _tool("t1", "fetch_web_page", {"url": "https://a.example"}),
            _tool("t2", "edit_itinerary_item", {"edits": [edit]}),
        ]
    )
    second = _response([SimpleNamespace(type="text", text="Done")])
    llm, result, status = _run([first, second])
    results = llm.calls[1][-1]["content"]
    assert [r["tool_use_id"] for r in results] == ["t1", "t2"]
    assert results[1]["content"] == chat_handler.TOOL_APPLIED_RESULT
    assert result["edit_items"] == [edit]


def test_edits_from_earlier_iteration_are_kept():
    e1 = {"find_title": "A"}
    e2 = {"find_title": "B"}
    first = _response(
        [
            _tool("t1", "edit_itinerary_item", {"edits": [e1]}),
            _tool("t2", "fetch_web_page", {"url": "https://a.example"}),
        ]
    )
    second = _response([_tool("t3", "edit_itinerary_item", {"edits": [e2]})])
    _, result, _ = _run([first, second])
    assert result["edit_items"] == [e1, e2]


def test_unexpected_error_returns_friendly_success():
    with patch.object(chat_handler, "make_llm", side_effect=RuntimeError("boom")):
        with patch.object(chat_handler, "_load_curated_venues", return_value=[]):
            result, status = chat_handler.create_chat_handler(
                1, {"message": "hi", "history": [], "trip_context": {}}
            )
    assert status == 200 and result["success"]
    assert "boom" not in result["response"]
