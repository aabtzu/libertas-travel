"""Trip documents: links, file uploads, caps, visibility, and cleanup."""

import io
import uuid

import pytest

import database as db
from agents.create import assets_handler

OWNER_ID = 1
STRANGER_ID = 999999
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


@pytest.fixture
def trip_link(app, tmp_path, monkeypatch):
    monkeypatch.setattr(assets_handler, "OUTPUT_DIR", tmp_path)
    link = f"doc_test_{uuid.uuid4().hex[:8]}.html"
    db.add_trip(OWNER_ID, {"title": "Doc Test Trip", "link": link}, {"days": [], "ideas": []})
    yield link
    db.delete_trip(OWNER_ID, link)


def _upload(client, link, name, data):
    return client.post(
        f"/api/trips/{link}/assets",
        data={"file": (io.BytesIO(data), name)},
        content_type="multipart/form-data",
    )


def _list(client, link):
    return client.get(f"/api/trips/{link}/assets").get_json()


def test_add_link_and_list(client, trip_link):
    res = client.post(
        f"/api/trips/{trip_link}/assets",
        json={"url": "https://docs.google.com/spreadsheets/d/abc", "title": "Trip sheet"},
    )
    assert res.status_code == 200
    docs = _list(client, trip_link)["assets"]
    assert len(docs) == 1
    assert docs[0]["kind"] == "link"
    assert docs[0]["original_name"] == "Trip sheet"
    assert docs[0]["url"] == "https://docs.google.com/spreadsheets/d/abc"


def test_link_title_defaults_to_host(client, trip_link):
    client.post(f"/api/trips/{trip_link}/assets", json={"url": "https://example.com/x"})
    assert _list(client, trip_link)["assets"][0]["original_name"] == "example.com"


@pytest.mark.parametrize("bad", ["javascript:alert(1)", "ftp://example.com/a", "not a url", ""])
def test_link_rejects_non_web_urls(client, trip_link, bad):
    res = client.post(f"/api/trips/{trip_link}/assets", json={"url": bad})
    assert res.status_code == 400
    assert "http" in res.get_json()["error"]
    assert _list(client, trip_link)["assets"] == []


def test_upload_file_stored_and_served_inline_for_images(client, trip_link, tmp_path):
    assert _upload(client, trip_link, "photo.png", PNG_BYTES).status_code == 200
    doc = _list(client, trip_link)["assets"][0]
    assert doc["kind"] == "file"
    assert doc["is_image"] is True
    assert any(tmp_path.rglob("*photo.png"))

    res = client.get(f"/api/trips/{trip_link}/assets/{doc['id']}/file")
    assert res.status_code == 200
    assert res.data == PNG_BYTES
    assert res.mimetype == "image/png"
    assert "attachment" not in res.headers.get("Content-Disposition", "")
    assert res.headers["X-Content-Type-Options"] == "nosniff"


def test_non_displayable_types_download_as_attachment(client, trip_link):
    _upload(client, trip_link, "notes.txt", b"hello")
    doc = _list(client, trip_link)["assets"][0]
    res = client.get(f"/api/trips/{trip_link}/assets/{doc['id']}/file")
    assert res.status_code == 200
    assert res.headers["Content-Disposition"].startswith("attachment")
    assert res.mimetype == "application/octet-stream"


@pytest.mark.parametrize("name", ["run.exe", "page.html", "page.htm", "noext"])
def test_upload_rejects_unsupported_types(client, trip_link, name):
    res = _upload(client, trip_link, name, b"data")
    assert res.status_code == 400
    assert "not supported" in res.get_json()["error"]


def test_upload_rejects_empty_file(client, trip_link):
    assert _upload(client, trip_link, "empty.txt", b"").status_code == 400


def test_per_file_cap(client, trip_link, monkeypatch):
    monkeypatch.setattr(assets_handler, "MAX_FILE_BYTES", 10)
    res = _upload(client, trip_link, "big.txt", b"x" * 11)
    assert res.status_code == 413
    assert "larger than" in res.get_json()["error"]
    assert _list(client, trip_link)["assets"] == []


def test_per_trip_cap(client, trip_link, monkeypatch):
    monkeypatch.setattr(assets_handler, "MAX_TRIP_BYTES", 15)
    assert _upload(client, trip_link, "a.txt", b"x" * 10).status_code == 200
    res = _upload(client, trip_link, "b.txt", b"x" * 10)
    assert res.status_code == 413
    assert "limit" in res.get_json()["error"]
    assert len(_list(client, trip_link)["assets"]) == 1


def test_delete_removes_row_and_file(client, trip_link, tmp_path):
    _upload(client, trip_link, "gone.txt", b"bye")
    doc = _list(client, trip_link)["assets"][0]
    assert client.delete(f"/api/trips/{trip_link}/assets/{doc['id']}").status_code == 200
    assert _list(client, trip_link)["assets"] == []
    assert not any(tmp_path.rglob("*gone.txt"))


def test_delete_link_leaves_other_files_alone(client, trip_link, tmp_path):
    _upload(client, trip_link, "keep.txt", b"keep")
    client.post(f"/api/trips/{trip_link}/assets", json={"url": "https://example.com"})
    link_doc = next(d for d in _list(client, trip_link)["assets"] if d["kind"] == "link")
    assert client.delete(f"/api/trips/{trip_link}/assets/{link_doc['id']}").status_code == 200
    assert any(tmp_path.rglob("*keep.txt"))


def test_link_has_no_file_to_serve(client, trip_link):
    client.post(f"/api/trips/{trip_link}/assets", json={"url": "https://example.com"})
    doc = _list(client, trip_link)["assets"][0]
    assert client.get(f"/api/trips/{trip_link}/assets/{doc['id']}/file").status_code == 404


def test_list_reports_usage_and_caps(client, trip_link):
    _upload(client, trip_link, "a.txt", b"12345")
    data = _list(client, trip_link)
    assert data["used_bytes"] == 5
    assert data["max_file_bytes"] == assets_handler.MAX_FILE_BYTES
    assert data["max_trip_bytes"] == assets_handler.MAX_TRIP_BYTES
    assert data["can_edit"] is True


def test_strangers_cannot_add_or_delete(client, trip_link):
    _upload(client, trip_link, "a.txt", b"hi")
    doc = _list(client, trip_link)["assets"][0]
    _, status = assets_handler.add_file_asset_handler(STRANGER_ID, trip_link, "b.txt", b"x")
    assert status == 403
    _, status = assets_handler.add_link_asset_handler(STRANGER_ID, trip_link, "https://a.com", "")
    assert status == 403
    _, status = assets_handler.delete_asset_handler(STRANGER_ID, trip_link, doc["id"])
    assert status == 403


def test_private_trip_documents_hidden_from_others(client, trip_link):
    _upload(client, trip_link, "a.txt", b"hi")
    doc = _list(client, trip_link)["assets"][0]
    for viewer in (None, STRANGER_ID):
        _, status = assets_handler.list_assets_handler(viewer, trip_link)
        assert status == 404
        path, asset = assets_handler.get_asset_file_path(viewer, trip_link, doc["id"])
        assert path is None and asset is None


def test_public_trip_documents_visible_to_everyone_but_read_only(client, trip_link):
    _upload(client, trip_link, "a.txt", b"hi")
    doc = _list(client, trip_link)["assets"][0]
    db.set_trip_public(OWNER_ID, trip_link, True)
    for viewer in (None, STRANGER_ID):
        result, status = assets_handler.list_assets_handler(viewer, trip_link)
        assert status == 200
        assert result["can_edit"] is False
        assert len(result["assets"]) == 1
        path, _ = assets_handler.get_asset_file_path(viewer, trip_link, doc["id"])
        assert path is not None


def test_document_from_another_trip_is_not_served(client, trip_link):
    other = f"doc_test_{uuid.uuid4().hex[:8]}.html"
    db.add_trip(OWNER_ID, {"title": "Doc Test Trip", "link": other}, {"days": [], "ideas": []})
    try:
        _upload(client, other, "a.txt", b"hi")
        doc = _list(client, other)["assets"][0]
        res = client.get(f"/api/trips/{trip_link}/assets/{doc['id']}/file")
        assert res.status_code == 404
        res = client.delete(f"/api/trips/{trip_link}/assets/{doc['id']}")
        assert res.status_code == 404
    finally:
        db.delete_trip(OWNER_ID, other)


def test_link_without_html_suffix_resolves(client, trip_link):
    stem = trip_link.removesuffix(".html")
    assert _upload(client, stem, "a.txt", b"hi").status_code == 200
    assert len(_list(client, trip_link)["assets"]) == 1


def test_deleting_trip_removes_document_files(client, trip_link, tmp_path):
    _upload(client, trip_link, "orphan.txt", b"x")
    assert any(tmp_path.rglob("*orphan.txt"))
    res = client.post("/api/delete-trip", json={"link": trip_link})
    assert res.status_code == 200
    assert not any(tmp_path.rglob("*orphan.txt"))
