"""Handler for trip documents (files and links): save, list, delete, serve, chat context."""

from __future__ import annotations

import mimetypes
import os
import re
import shutil
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse

import database as db
from agents.create.file_parsers import SUPPORTED_EXTENSIONS
from database.assets import (
    delete_asset,
    get_asset_by_id,
    get_assets_for_trip,
    get_extracted_texts_for_trip,
    get_trip_assets_total_size,
    save_asset,
)

OUTPUT_DIR = Path(os.environ.get("OUTPUT_DIR", Path(__file__).parent.parent.parent / "output"))

MAX_FILE_BYTES = int(os.environ.get("TRIP_DOC_MAX_FILE_BYTES", 10 * 1024 * 1024))
MAX_TRIP_BYTES = int(os.environ.get("TRIP_DOC_MAX_TRIP_BYTES", 50 * 1024 * 1024))
MAX_URL_LENGTH = 2000
MAX_TITLE_LENGTH = 200

KIND_FILE = "file"
KIND_LINK = "link"

# HTML is excluded: an uploaded page served from this origin could run script.
DOC_EXTENSIONS = (set(SUPPORTED_EXTENSIONS) - {".html", ".htm"}) | {
    ".docx",
    ".doc",
    ".xls",
    ".pptx",
    ".md",
    ".gif",
    ".webp",
    ".heic",
}

# Only these types are displayed in the browser. Everything else downloads.
INLINE_IMAGE_MIMES = {"image/png", "image/jpeg", "image/gif", "image/webp"}
INLINE_MIMES = INLINE_IMAGE_MIMES | {"application/pdf"}


def _sanitize_name(name: str) -> str:
    """Strip unsafe characters from a filename, keeping alphanum, dot, dash, underscore."""
    return re.sub(r"[^\w.\-]", "_", name)[:200]


def _normalize_link(link: str) -> str:
    """DB stores trip links with a .html suffix; URL path params arrive without it."""
    return link if link.endswith(".html") else link + ".html"


def _assets_dir(trip_link: str) -> Path:
    """Return the directory where assets for a trip are stored."""
    stem = trip_link.removesuffix(".html") if trip_link.endswith(".html") else trip_link
    return OUTPUT_DIR / "assets" / stem


def can_view_trip_docs(user_id: int | None, link: str) -> bool:
    """Owner, editors, and anyone at all when the trip is public may view documents."""
    if db.get_trip_owner(link) is None:
        return False
    if user_id and db.can_user_edit_trip(link, user_id):
        return True
    return bool(db.is_trip_public(link))


def save_trip_asset(
    trip_link: str,
    original_name: str,
    file_data: bytes,
    mime_type: str,
    extracted_text: str | None = None,
) -> int | None:
    """Write file to disk and record asset in DB. Returns asset id or None."""
    assets_dir = _assets_dir(trip_link)
    assets_dir.mkdir(parents=True, exist_ok=True)

    safe_name = _sanitize_name(original_name)
    stored_filename = f"{int(time.time())}_{uuid.uuid4().hex[:8]}_{safe_name}"
    (assets_dir / stored_filename).write_bytes(file_data)

    return save_asset(
        trip_link=trip_link,
        original_name=original_name,
        stored_filename=stored_filename,
        mime_type=mime_type,
        file_size=len(file_data),
        extracted_text=extracted_text,
    )


def _serialize(a: dict) -> dict:
    mime = a.get("mime_type") or ""
    return {
        "id": a["id"],
        "kind": a.get("kind") or KIND_FILE,
        "original_name": a["original_name"],
        "url": a.get("url") or "",
        "mime_type": mime,
        "file_size": a["file_size"] or 0,
        "created_at": str(a["created_at"]),
        "is_image": mime in INLINE_IMAGE_MIMES,
        "item_ref": a.get("item_ref") or "",
    }


def list_assets_handler(user_id: int | None, link: str) -> tuple[dict, int]:
    """Return the documents for a trip the user can view, plus usage and caps."""
    link = _normalize_link(link)
    if not can_view_trip_docs(user_id, link):
        return {"error": "Trip not found"}, 404

    return {
        "assets": [_serialize(a) for a in get_assets_for_trip(link)],
        "can_edit": bool(user_id and db.can_user_edit_trip(link, user_id)),
        "used_bytes": get_trip_assets_total_size(link),
        "max_file_bytes": MAX_FILE_BYTES,
        "max_trip_bytes": MAX_TRIP_BYTES,
    }, 200


def add_file_asset_handler(
    user_id: int, link: str, filename: str, file_data: bytes
) -> tuple[dict, int]:
    """Store an uploaded document after checking permission, type, and size caps."""
    link = _normalize_link(link)
    if not db.can_user_edit_trip(link, user_id):
        return {"error": "You do not have permission to add documents to this trip."}, 403

    ext = Path(filename).suffix.lower()
    if ext not in DOC_EXTENSIONS:
        return {"error": f"Files of type '{ext or 'unknown'}' are not supported."}, 400
    if not file_data:
        return {"error": "That file is empty."}, 400
    if len(file_data) > MAX_FILE_BYTES:
        return {"error": f"That file is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB."}, 413
    if get_trip_assets_total_size(link) + len(file_data) > MAX_TRIP_BYTES:
        return {
            "error": f"This trip has reached its {MAX_TRIP_BYTES // (1024 * 1024)} MB document limit."
        }, 413

    mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    asset_id = save_trip_asset(link, filename, file_data, mime)
    if not asset_id:
        return {"error": "Trip not found"}, 404
    return {"ok": True, "id": asset_id}, 200


def add_link_asset_handler(user_id: int, link: str, url: str, title: str) -> tuple[dict, int]:
    """Store a web link as a trip document."""
    link = _normalize_link(link)
    if not db.can_user_edit_trip(link, user_id):
        return {"error": "You do not have permission to add documents to this trip."}, 403

    url = (url or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc or len(url) > MAX_URL_LENGTH:
        return {"error": "Enter a full web address starting with http:// or https://"}, 400

    title = (title or "").strip()[:MAX_TITLE_LENGTH] or parsed.netloc
    asset_id = save_asset(
        trip_link=link,
        original_name=title,
        stored_filename="",
        mime_type="",
        file_size=0,
        kind=KIND_LINK,
        url=url,
    )
    if not asset_id:
        return {"error": "Trip not found"}, 404
    return {"ok": True, "id": asset_id}, 200


def delete_asset_handler(user_id: int, link: str, asset_id: int) -> tuple[dict, int]:
    """Delete a document from disk and DB after verifying edit access."""
    link = _normalize_link(link)
    if not db.can_user_edit_trip(link, user_id):
        return {"error": "Not authorized"}, 403

    asset = get_asset_by_id(asset_id)
    if not asset or asset.get("link") != link:
        return {"error": "Document not found"}, 404

    if asset.get("kind") != KIND_LINK and asset.get("stored_filename"):
        try:
            path = _assets_dir(link) / asset["stored_filename"]
            if path.is_file():
                path.unlink()
        except OSError as e:
            print(f"[assets] Warning: could not remove file: {e}")

    if not delete_asset(asset_id, link):
        return {"error": "Could not delete document"}, 500
    return {"ok": True}, 200


def get_asset_file_path(
    user_id: int | None, link: str, asset_id: int
) -> tuple[Path | None, dict | None]:
    """Return (file_path, asset_row) for serving a file to a viewer. None if not found."""
    link = _normalize_link(link)
    if not can_view_trip_docs(user_id, link):
        return None, None
    asset = get_asset_by_id(asset_id)
    if not asset or asset.get("link") != link:
        return None, None
    if asset.get("kind") == KIND_LINK or not asset.get("stored_filename"):
        return None, asset
    path = _assets_dir(link) / asset["stored_filename"]
    if not path.is_file():
        return None, asset
    return path, asset


def remove_trip_asset_files(link: str) -> None:
    """Delete every stored document file for a trip (rows go with the trip via cascade)."""
    shutil.rmtree(_assets_dir(_normalize_link(link)), ignore_errors=True)


def get_assets_context_for_chat(link: str) -> str:
    """Return extracted text from all assets, formatted for LLM context injection."""
    texts = get_extracted_texts_for_trip(link)
    if not texts:
        return ""
    parts = []
    for i, text in enumerate(texts, 1):
        parts.append(f"### Source document {i}\n{text.strip()}")
    return "\n\n".join(parts)
