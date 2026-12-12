"""Admin blueprint: debug info, trip regeneration, venue management."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from flask import Blueprint, g, request

import database as db
from agents.common.flask_utils import json_err, json_ok, require_auth
from agents.common.venue_capture import save_venue_to_curated

admin_bp = Blueprint("admin", __name__)

OUTPUT_DIR = Path(os.environ.get("OUTPUT_DIR", Path(__file__).parent.parent.parent / "output"))

_SQL_COUNT_USERS = "SELECT COUNT(*) FROM users"
_SQL_COUNT_TRIPS = "SELECT COUNT(*) FROM trips"
_SQL_LIST_RECENT_TRIPS = (
    "SELECT id, user_id, title, link, created_at FROM trips ORDER BY created_at DESC LIMIT 10"
)
_SQL_LIST_RECENT_USERS = (
    "SELECT id, username, email, created_at FROM users ORDER BY created_at DESC LIMIT 10"
)
# These use _last_24h_clause() which differs per backend, so built at call time
_SQL_NEW_USERS_24H = "SELECT COUNT(*) FROM users WHERE created_at > {clause}"
_SQL_NEW_TRIPS_24H = "SELECT COUNT(*) FROM trips WHERE created_at > {clause}"


def _last_24h_clause() -> str:
    """SQL fragment for "rows created in the last 24 hours". Differs
    between Postgres and SQLite, keep both variants centralized here."""
    return "NOW() - INTERVAL '24 hours'" if db.USE_POSTGRES else "datetime('now', '-1 day')"


@admin_bp.get("/api/debug")
def debug():
    """Internal diagnostics. Protected by SECRET_KEY (X-Admin-Key header)
    so the endpoint can't be scraped by random visitors, it lists trip
    titles, user counts, file system state, and env-var presence."""
    secret_key = os.environ.get("SECRET_KEY", "")
    provided = request.headers.get("X-Admin-Key", "")
    if not secret_key or provided != secret_key:
        return json_err("Unauthorized", status=401)

    from agents.explore.handler import load_venues

    debug_info: dict = {
        "output_dir": str(OUTPUT_DIR),
        "output_dir_exists": OUTPUT_DIR.exists(),
        "output_dir_is_dir": OUTPUT_DIR.is_dir() if OUTPUT_DIR.exists() else False,
        "env_output_dir": os.environ.get("OUTPUT_DIR", "NOT SET"),
        "env_port": os.environ.get("PORT", "NOT SET"),
        "cwd": os.getcwd(),
    }

    if OUTPUT_DIR.exists():
        try:
            files = list(OUTPUT_DIR.iterdir())
            debug_info["output_files"] = [f.name for f in files if f.is_file()]
            debug_info["output_file_count"] = len([f for f in files if f.is_file()])
        except Exception as e:
            debug_info["output_files_error"] = str(e)

    uploads_dir = OUTPUT_DIR / "uploads"
    if uploads_dir.exists():
        try:
            uploads = list(uploads_dir.iterdir())
            debug_info["uploaded_files"] = [f.name for f in uploads]
            debug_info["uploaded_file_count"] = len(uploads)
        except Exception as e:
            debug_info["uploaded_files_error"] = str(e)

    try:
        result = subprocess.run(
            ["df", "-h", str(OUTPUT_DIR)], capture_output=True, text=True, timeout=5
        )
        debug_info["disk_space"] = result.stdout
    except Exception as e:
        debug_info["disk_space_error"] = str(e)

    try:
        with db.get_db() as conn:
            cursor = conn.cursor()
            cursor.execute(_SQL_COUNT_USERS)
            debug_info["users_count"] = cursor.fetchone()[0]
            cursor.execute(_SQL_COUNT_TRIPS)
            debug_info["trips_count"] = cursor.fetchone()[0]

            # Usage in the last 24h, quick health check
            clause = _last_24h_clause()
            cursor.execute(_SQL_NEW_USERS_24H.format(clause=clause))
            debug_info["new_users_24h"] = cursor.fetchone()[0]
            cursor.execute(_SQL_NEW_TRIPS_24H.format(clause=clause))
            debug_info["new_trips_24h"] = cursor.fetchone()[0]

            # Recent trips (with timestamps now)
            cursor.execute(_SQL_LIST_RECENT_TRIPS)
            debug_info["trips"] = [
                {
                    "id": row[0],
                    "user_id": row[1],
                    "title": row[2],
                    "link": row[3],
                    "created_at": str(row[4]),
                }
                for row in cursor.fetchall()
            ]

            # Recent signups, most useful for monitoring a launch
            cursor.execute(_SQL_LIST_RECENT_USERS)
            debug_info["recent_users"] = [
                {
                    "id": row[0],
                    "username": row[1],
                    "email": row[2],
                    "created_at": str(row[3]),
                }
                for row in cursor.fetchall()
            ]
    except Exception as e:
        debug_info["trips_error"] = str(e)

    try:
        venues_seed_csv = Path(__file__).parent.parent.parent / "data" / "venues_seed.csv"

        if request.args.get("reimport_venues"):
            import agents.explore.handler as explore_handler
            from agents.explore.handler import _venues_cache as _vc  # noqa: F401

            explore_handler._venues_cache = None
            if venues_seed_csv.exists():
                imported = db.import_venues_from_csv(str(venues_seed_csv), source="curated")
                debug_info["reimport_result"] = f"Imported {imported} venues"
            else:
                debug_info["reimport_result"] = "CSV not found"

        if request.args.get("geocode_missing"):
            from scripts.geocode_venues import geocode_address

            venues = load_venues()
            missing = [v for v in venues if not v.get("latitude") or not v.get("longitude")]
            debug_info["geocode_total_missing"] = len(missing)
            geocoded = 0
            failed = 0
            results = []
            import time

            for v in missing[:50]:
                name = v.get("name", "")
                city = v.get("city", "")
                country = v.get("country", "")
                lat, lng = geocode_address(name, city, country)
                if lat and lng:
                    db.update_venue_coordinates(v["id"], lat, lng)
                    geocoded += 1
                    results.append(f"✓ {name}: {lat:.4f}, {lng:.4f}")
                else:
                    lat, lng = geocode_address("", city, country)
                    if lat and lng:
                        db.update_venue_coordinates(v["id"], lat, lng)
                        geocoded += 1
                        results.append(f"✓ {name} (city-level): {lat:.4f}, {lng:.4f}")
                    else:
                        failed += 1
                        results.append(f"✗ {name}: NOT FOUND")
                time.sleep(1.1)

            import agents.explore.handler as explore_handler

            explore_handler._venues_cache = None
            debug_info["geocode_result"] = f"Geocoded {geocoded}, failed {failed}"
            debug_info["geocode_details"] = results

        venue_count = db.get_venue_count()
        debug_info["venue_count"] = venue_count
        debug_info["venues_seed_csv"] = str(venues_seed_csv)
        debug_info["venues_seed_exists"] = venues_seed_csv.exists()

        if venue_count > 0:
            stats = db.get_venue_stats()
            debug_info["venues_by_state"] = dict(list(stats.get("by_state", {}).items())[:15])
            debug_info["venues_by_country"] = stats.get("by_country", {})

    except Exception as e:
        debug_info["venue_error"] = str(e)

    return json_ok(debug_info)


@admin_bp.post("/api/admin/seed")
def seed_demo():
    """Seed (or re-seed) demo trips owned by the system demo user.

    Protected by SECRET_KEY: caller must send ``X-Admin-Key: <SECRET_KEY>``
    header so this endpoint is safe to expose without login.
    """
    import os

    secret_key = os.environ.get("SECRET_KEY", "")
    provided = request.headers.get("X-Admin-Key", "")
    if not secret_key or provided != secret_key:
        return json_err("Unauthorized", status=401)

    force = request.args.get("force", "").lower() in ("1", "true", "yes")
    from agents.admin.handler import seed_demo_trips

    results = seed_demo_trips(force=force)
    return json_ok({"success": True, **results})


@admin_bp.post("/api/admin/retry-geocoding")
def admin_retry_geocoding():
    """Re-geocode a trip by link. Protected by SECRET_KEY (X-Admin-Key header).

    Body JSON: {"link": "paris_provence_adventure.html"}
    """
    import os

    secret_key = os.environ.get("SECRET_KEY", "")
    provided = request.headers.get("X-Admin-Key", "")
    if not secret_key or provided != secret_key:
        return json_err("Unauthorized", status=401)

    from agents.admin.handler import admin_retry_geocoding as _retry

    data = request.get_json(silent=True) or {}
    link = data.get("link", "").strip()
    if not link:
        return json_err("No trip link provided")

    result = _retry(link)
    return json_ok(result)


@admin_bp.post("/api/admin/regen-stuck-trips")
def admin_regen_stuck_trips():
    """Find and re-geocode every trip in the stuck state (map_status='ready'
    but no map_data). One-shot bulk fix, same self-healing the trip page
    does on view, but applied to the whole table at once.

    Protected by SECRET_KEY (X-Admin-Key header). Returns the list of
    links that were re-queued plus the count.
    """
    secret_key = os.environ.get("SECRET_KEY", "")
    provided = request.headers.get("X-Admin-Key", "")
    if not secret_key or provided != secret_key:
        return json_err("Unauthorized", status=401)

    from agents.admin.handler import regen_all_stuck_trips

    result = regen_all_stuck_trips()
    return json_ok(result)


@admin_bp.post("/api/admin/add-trip")
def admin_add_trip():
    """Create or update a trip for any user. Protected by SECRET_KEY.

    Body JSON: {"username": "...", "title": "...", "link": "...", "itinerary_data": {...}, "trip_type": "...", "is_public": true}
    """
    import os

    secret_key = os.environ.get("SECRET_KEY", "")
    provided = request.headers.get("X-Admin-Key", "")
    if not secret_key or provided != secret_key:
        return json_err("Unauthorized", status=401)

    data = request.get_json(silent=True) or {}
    username = data.get("username", "")
    title = data.get("title", "")
    if not title:
        return json_err("title required")

    # Find user by username
    user = db.get_user_by_username(username) if username else None
    user_id = user["id"] if user else db.ensure_demo_user()

    link = data.get("link", "")
    if not link:
        import re

        link = re.sub(r"[^\w\s-]", "", title).strip().replace(" ", "_").lower() + ".html"

    trip_data = {
        "title": title,
        "link": link,
        "trip_type": data.get("trip_type", "itinerary"),
        "map_status": "pending",
    }

    itinerary_data = data.get("itinerary_data")
    db.add_trip(user_id, trip_data, itinerary_data)

    if data.get("is_public"):
        db.set_trip_public(user_id, link, True)

    return json_ok({"success": True, "link": link, "user_id": user_id})


@admin_bp.post("/api/admin/add-venues")
def admin_add_venues():
    """Bulk-add curated venues. Protected by SECRET_KEY (X-Admin-Key header).

    Body JSON: {"venues": [{"name": "...", "city": "...", ...}, ...]}
    Missing fields (cuisine_type, venue_type, description) are filled by Haiku.
    """
    secret_key = os.environ.get("SECRET_KEY", "")
    provided = request.headers.get("X-Admin-Key", "")
    if not secret_key or provided != secret_key:
        return json_err("Unauthorized", status=401)

    data = request.get_json(silent=True) or {}
    venues = data.get("venues", [])
    if not venues:
        return json_err("No venues provided")

    added = 0
    skipped = 0
    for v in venues:
        result = save_venue_to_curated(
            name=v.get("name", ""),
            city=v.get("city", ""),
            notes=v.get("notes", ""),
            venue_type=v.get("venue_type", ""),
        )
        if result["saved"]:
            added += 1
        else:
            skipped += 1

    return json_ok({"success": True, "added": added, "skipped": skipped})


@admin_bp.post("/api/admin/delete-venue")
def admin_delete_venue():
    """Delete a venue by name + city. Protected by SECRET_KEY (X-Admin-Key header).

    Body JSON: {"name": "Frenchie", "city": "New York"}
    """
    import os

    secret_key = os.environ.get("SECRET_KEY", "")
    provided = request.headers.get("X-Admin-Key", "")
    if not secret_key or provided != secret_key:
        return json_err("Unauthorized", status=401)

    data = request.get_json(silent=True) or {}
    name = data.get("name", "").strip()
    city = data.get("city", "").strip()
    if not name or not city:
        return json_err("name and city are required")

    deleted = db.delete_venue_by_name_and_city(name, city)
    if deleted:
        return json_ok({"success": True, "deleted": f"{name} in {city}"})
    return json_err(f"No venue found matching name='{name}' city='{city}'", status=404)


@admin_bp.post("/api/admin/delete-trip")
def admin_delete_trip():
    """Delete a single trip by username + link. Useful when a trip needs
    to come out of the public list (or out entirely) and the owner can't
    log in to do it themselves, common for the `demo` user.

    Protected by SECRET_KEY (X-Admin-Key header).

    Body JSON: {"username": "<owner>", "link": "<trip-link.html>"}
    """
    secret_key = os.environ.get("SECRET_KEY", "")
    provided = request.headers.get("X-Admin-Key", "")
    if not secret_key or provided != secret_key:
        return json_err("Unauthorized", status=401)

    data = request.get_json(silent=True) or {}
    username = data.get("username", "").strip()
    link = data.get("link", "").strip()
    if not username or not link:
        return json_err("Both 'username' and 'link' are required")

    user = db.get_user_by_username(username)
    if not user:
        return json_err(f"No user named '{username}' found", status=404)

    deleted = db.delete_trip(user["id"], link)
    if not deleted:
        return json_err(f"No trip with link '{link}' found for user '{username}'", status=404)

    print(f"[ADMIN] Deleted trip '{link}' from user '{username}'", flush=True)
    return json_ok({"success": True, "username": username, "link": link})


@admin_bp.post("/api/admin/set-user-email")
def admin_set_user_email():
    """Set the email address for a user by username. Protected by SECRET_KEY.

    Body JSON: {"username": "aab", "email": "aabtzu@gmail.com"}
    """
    secret_key = os.environ.get("SECRET_KEY", "")
    provided = request.headers.get("X-Admin-Key", "")
    if not secret_key or provided != secret_key:
        return json_err("Unauthorized", status=401)

    data = request.get_json(silent=True) or {}
    username = data.get("username", "").strip()
    email = data.get("email", "").strip().lower()
    if not username or not email:
        return json_err("username and email are required")

    updated = db.set_user_email(username, email)
    if not updated:
        return json_err(f"No user named '{username}' found", status=404)

    print(f"[ADMIN] Set email for user '{username}' to '{email}'", flush=True)
    return json_ok({"success": True, "username": username, "email": email})


@admin_bp.post("/api/admin/delete-user")
def admin_delete_user():
    """Delete a user (and their trips, via FK CASCADE) by username. Useful
    for cleaning up test/abandoned accounts pre-launch.

    Protected by SECRET_KEY (X-Admin-Key header).
    Refuses to delete the demo system user, that account owns the
    demo trips that every new visitor sees.

    Body JSON: {"username": "<name>"}
    """
    secret_key = os.environ.get("SECRET_KEY", "")
    provided = request.headers.get("X-Admin-Key", "")
    if not secret_key or provided != secret_key:
        return json_err("Unauthorized", status=401)

    data = request.get_json(silent=True) or {}
    username = data.get("username", "").strip()
    if not username:
        return json_err("No username provided")

    # Hardcoded refuse-list. The demo user is owned by the system; deleting
    # it would orphan the curated demo trips on every fresh visit.
    if username in {"demo", "system"}:
        return json_err(f"Refusing to delete protected user '{username}'", status=400)

    deleted = db.delete_user_by_username(username)
    if not deleted:
        return json_err(f"No user named '{username}' found", status=404)

    print(f"[ADMIN] Deleted user '{username}' (and their trips via CASCADE)", flush=True)
    return json_ok({"success": True, "username": username})


@admin_bp.post("/api/regenerate-all-trips")
@require_auth
def regenerate_all_trips():
    from agents.admin.handler import regenerate_all_trip_html

    results = regenerate_all_trip_html(g.user_id)
    return json_ok(
        {
            "success": True,
            "regenerated": results["regenerated"],
            "skipped": results["skipped"],
            "errors": results["errors"],
        }
    )


@admin_bp.post("/api/admin/grant-edit")
def admin_grant_edit():
    """Directly grant edit access on a trip to a user by email, bypassing the invite flow.

    Use this to restore lost collaborator access.

    Protected by SECRET_KEY (X-Admin-Key header).

    Body JSON: {"trip_link": "<trip.html>", "email": "<user@example.com>"}
    """
    secret_key = os.environ.get("SECRET_KEY", "")
    provided = request.headers.get("X-Admin-Key", "")
    if not secret_key or provided != secret_key:
        return json_err("Unauthorized", status=401)

    data = request.get_json(silent=True) or {}
    trip_link = data.get("trip_link", "").strip()
    email = data.get("email", "").strip()
    if not trip_link or not email:
        return json_err("Both 'trip_link' and 'email' are required")

    from database.collaborators import grant_edit_access

    result = grant_edit_access(trip_link, email, granted_by=1)
    if "error" in result:
        return json_err(result["error"], status=404)
    return json_ok(result)


@admin_bp.get("/api/admin/trip-owner")
def admin_trip_owner():
    """Look up who owns a trip.

    Protected by SECRET_KEY (X-Admin-Key header).
    Query param: ?trip_link=<trip.html>
    """
    secret_key = os.environ.get("SECRET_KEY", "")
    provided = request.headers.get("X-Admin-Key", "")
    if not secret_key or provided != secret_key:
        return json_err("Unauthorized", status=401)

    trip_link = request.args.get("trip_link", "").strip()
    if not trip_link:
        return json_err("'trip_link' query param is required")

    owner_id = db.get_trip_owner(trip_link)
    if not owner_id:
        return json_err(f"No trip found with link '{trip_link}'", status=404)

    owner = db.get_user_by_id(owner_id)
    return json_ok(
        {
            "trip_link": trip_link,
            "owner_id": owner_id,
            "owner_username": owner.get("username") if owner else None,
            "owner_email": owner.get("email") if owner else None,
        }
    )


@admin_bp.post("/api/admin/transfer-trip")
def admin_transfer_trip():
    """Transfer trip ownership to a different user by email.

    Protected by SECRET_KEY (X-Admin-Key header).
    Body JSON: {"trip_link": "<trip.html>", "new_owner_email": "<email>"}
    """
    secret_key = os.environ.get("SECRET_KEY", "")
    provided = request.headers.get("X-Admin-Key", "")
    if not secret_key or provided != secret_key:
        return json_err("Unauthorized", status=401)

    data = request.get_json(silent=True) or {}
    trip_link = data.get("trip_link", "").strip()
    new_owner_email = data.get("new_owner_email", "").strip()
    if not trip_link or not new_owner_email:
        return json_err("Both 'trip_link' and 'new_owner_email' are required")

    try:
        new_owner = db.get_user_by_email(new_owner_email)
    except Exception as exc:
        return json_err(f"DB error looking up user: {exc}", status=500)

    if not new_owner:
        return json_err(f"No user found with email '{new_owner_email}'", status=404)

    try:
        transferred = db.transfer_trip_ownership(trip_link, new_owner["id"])
    except Exception as exc:
        return json_err(f"DB error transferring ownership: {exc}", status=500)

    if not transferred:
        return json_err(f"No trip found with link '{trip_link}'", status=404)

    return json_ok(
        {"success": True, "new_owner_username": new_owner.get("username"), "trip_link": trip_link}
    )


@admin_bp.post("/api/admin/test-writeup")
def admin_test_writeup():
    """Generate a write-up for any trip without auth, for testing.

    Protected by SECRET_KEY (X-Admin-Key header).
    Body JSON: {"trip_link": "<trip.html>", "directive": "optional filter"}
    Returns the raw write-up text so it can be inspected without the editor UI.
    """
    import os

    secret_key = os.environ.get("SECRET_KEY", "")
    provided = request.headers.get("X-Admin-Key", "")
    if not secret_key or provided != secret_key:
        return json_err("Unauthorized", status=401)

    data = request.get_json(silent=True) or {}
    trip_link = (data.get("trip_link") or "").strip()
    directive = (data.get("directive") or "").strip()
    if not trip_link:
        return json_err("'trip_link' is required")

    owner_id = db.get_trip_owner(trip_link)
    if not owner_id:
        return json_err(f"Trip not found: {trip_link}", status=404)

    from agents.trips.handler import generate_writeup_for_trip

    result, status = generate_writeup_for_trip(owner_id, trip_link, directive=directive)
    if status != 200:
        return json_err(result.get("error", "Unknown error"), status=status)
    return json_ok(result)


@admin_bp.get("/api/admin/token-usage")
def admin_token_usage():
    """Return per-user daily and all-time token usage summary.

    Protected by X-Admin-Key header.
    """
    import os

    secret_key = os.environ.get("SECRET_KEY", "")
    provided = request.headers.get("X-Admin-Key", "")
    if not secret_key or provided != secret_key:
        return json_err("Unauthorized", status=401)

    daily_limit = int(os.environ.get("DAILY_TOKEN_LIMIT", "150000"))
    rows = db.get_all_usage_summary()
    return json_ok({"daily_limit": daily_limit, "users": rows})
