"""Trip documents blueprint: list, add (file or link), delete, and serve trip documents."""

from __future__ import annotations

from flask import Blueprint, Response, g, request, send_file

from agents.common.flask_utils import json_err, json_ok, require_auth
from agents.create import assets_handler

docs_bp = Blueprint("docs", __name__)

# Multipart framing and form fields add a little on top of the file itself.
_UPLOAD_OVERHEAD_BYTES = 1024 * 1024


def _result(result: dict, status: int):
    if status == 200:
        return json_ok(result)
    return json_err(result.get("error", "Error"), status=status)


@docs_bp.get("/api/trips/<link>/assets")
def list_trip_assets(link: str):
    """Visible to anyone who can view the trip, including anonymous viewers of public trips."""
    return _result(*assets_handler.list_assets_handler(g.user_id, link))


@docs_bp.post("/api/trips/<link>/assets")
@require_auth
def add_trip_asset(link: str):
    """Add a link (JSON body) or upload a file (multipart field 'file')."""
    upload = request.files.get("file")
    if upload is None:
        data = request.get_json(silent=True) or {}
        return _result(
            *assets_handler.add_link_asset_handler(
                g.user_id, link, data.get("url", ""), data.get("title", "")
            )
        )

    max_bytes = assets_handler.MAX_FILE_BYTES
    if request.content_length and request.content_length > max_bytes + _UPLOAD_OVERHEAD_BYTES:
        return json_err(f"That file is larger than {max_bytes // (1024 * 1024)} MB.", status=413)
    file_data = upload.read(max_bytes + 1)
    return _result(
        *assets_handler.add_file_asset_handler(g.user_id, link, upload.filename or "", file_data)
    )


@docs_bp.delete("/api/trips/<link>/assets/<int:asset_id>")
@require_auth
def delete_trip_asset(link: str, asset_id: int):
    return _result(*assets_handler.delete_asset_handler(g.user_id, link, asset_id))


@docs_bp.get("/api/trips/<link>/assets/<int:asset_id>/file")
def serve_trip_asset(link: str, asset_id: int):
    """Serve a stored file. Images and PDFs display inline; every other type downloads."""
    file_path, asset = assets_handler.get_asset_file_path(g.user_id, link, asset_id)
    if asset is None:
        return json_err("Document not found", status=404)
    if file_path is None:
        return json_err("File not found", status=404)

    mime = asset.get("mime_type") or ""
    inline = mime in assets_handler.INLINE_MIMES
    response: Response = send_file(
        file_path,
        mimetype=mime if inline else "application/octet-stream",
        as_attachment=not inline,
        download_name=asset["original_name"],
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response
