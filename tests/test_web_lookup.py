"""Fill Missing Links: web lookup parsing, validation, and failure reporting."""

from unittest.mock import patch

from agents.trips import link_resolver, web_lookup

GOOD = '{"website": "https://mountainside.example", "maps": "https://maps.app.goo.gl/abc"}'


def test_parse_accepts_valid_urls_in_prose():
    out = web_lookup.parse_lookup_reply(f"Here you go:\n{GOOD}")
    assert out == {"website": "https://mountainside.example", "maps": "https://maps.app.goo.gl/abc"}


def test_parse_rejects_bad_values():
    reply = '{"website": "javascript:alert(1)", "maps": "https://evil.example/maps"}'
    assert web_lookup.parse_lookup_reply(reply) == {}
    assert web_lookup.parse_lookup_reply("no json") == {}
    assert web_lookup.parse_lookup_reply('{"website": null, "maps": null}') == {}


def test_maps_url_not_accepted_as_website():
    reply = '{"website": "https://www.google.com/maps/place/x", "maps": null}'
    assert web_lookup.parse_lookup_reply(reply) == {}


def _data():
    return {
        "ideas": [],
        "days": [{"items": [{"title": "Mountainside Bar and Grill", "location": "Mammoth Lakes"}]}],
    }


def test_fill_uses_web_results():
    data = _data()
    with patch.object(
        link_resolver,
        "lookup_items",
        return_value=[
            {"website": "https://mountainside.example", "maps": "https://maps.app.goo.gl/abc"}
        ],
    ):
        result = link_resolver._fill_links_from_web(
            [i for d in data["days"] for i in d["items"]], "Mammoth"
        )
    item = data["days"][0]["items"][0]
    assert item["website"] == "https://mountainside.example"
    assert item["google_maps_link"] == "https://maps.app.goo.gl/abc"
    assert result["websites_added"] == 1 and result["maps_added"] == 1


def test_failed_lookup_is_reported_and_maps_search_fallback_used():
    items = [i for d in _data()["days"] for i in d["items"]]
    with patch.object(link_resolver, "lookup_items", return_value=[None]):
        result = link_resolver._fill_links_from_web(items, "Mammoth")
    assert result["lookup_failed"] == 1 and result["websites_added"] == 0
    assert items[0]["google_maps_link"].startswith("https://www.google.com/maps/search/")
    assert result["maps_search_links_added"] == 1


def test_items_over_cap_are_skipped_and_reported():
    items = [{"title": f"Place {n}"} for n in range(5)]
    with (
        patch.object(link_resolver, "MAX_LOOKUPS_PER_RUN", 2),
        patch.object(link_resolver, "lookup_items", return_value=[{}, {}]),
    ):
        result = link_resolver._fill_links_from_web(items, "T")
    assert result["skipped"] == 3


def test_lookup_item_treats_search_error_as_failure():
    with patch.object(web_lookup, "make_web_search_bot") as mk:
        mk.return_value.search.return_value = "Search failed: boom"
        assert web_lookup.lookup_item({"title": "X"}, "T") is None
