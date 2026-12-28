"""Pages blueprint: HTML page routes for the Libertas UI."""

from __future__ import annotations

import os

from flask import Blueprint, Response, g, redirect, render_template

import database as db
from agents.common.flask_utils import require_auth
from agents.common.templates import get_footer_html, get_nav_html
from agents.itinerary import geocoding_worker
from agents.itinerary.templates import generate_trips_page
from agents.pages.recommendation_view import build_recommendation_context, build_writeup_context

pages_bp = Blueprint("pages", __name__, template_folder="templates")


def _html(content: str) -> Response:
    return Response(content, mimetype="text/html")


@pages_bp.get("/manifest.json")
def manifest():
    """PWA manifest - enables Android 'Add to Home Screen' and Web Share Target."""
    import json

    data = {
        "name": "Libertas",
        "short_name": "Libertas",
        "description": "Trip planner",
        "start_url": "/",
        "display": "standalone",
        "background_color": "#1a1a2e",
        "theme_color": "#667eea",
        "icons": [
            {"src": "/static/images/icon-192.png", "sizes": "192x192", "type": "image/png"},
            {"src": "/static/images/icon-512.png", "sizes": "512x512", "type": "image/png"},
            {"src": "/static/favicon.svg", "sizes": "any", "type": "image/svg+xml"},
        ],
        "share_target": {
            "action": "/import",
            "method": "GET",
            "params": {
                "title": "title",
                "text": "text",
                "url": "url",
            },
        },
    }
    return Response(json.dumps(data), mimetype="application/manifest+json")


@pages_bp.get("/app-config.js")
def app_config_js():
    """Serve shared Python constants as a JS file so the frontend has one source of truth.

    All constants injected here are derived from the Python side; the JS copies
    in main.js are removed. Add any future Python-to-JS constant here.
    """
    import json

    from agents.common.categories import CANONICAL_CATEGORIES, CATEGORY_COLORS, CATEGORY_ICONS
    from agents.create.file_parsers import SUPPORTED_EXTENSIONS

    js = (
        f"window.CATEGORY_ICONS = {json.dumps(CATEGORY_ICONS)};\n"
        f"window.CATEGORY_COLORS = {json.dumps(CATEGORY_COLORS)};\n"
        f"window.LIBERTAS_ALLOWED_EXTENSIONS = {json.dumps(SUPPORTED_EXTENSIONS)};\n"
        f"window.LIBERTAS_CATEGORIES = {json.dumps(sorted(CANONICAL_CATEGORIES))};\n"
    )
    return Response(js, mimetype="application/javascript")


@pages_bp.get("/app-config.css")
def app_config_css():
    """Serve the category palette as CSS custom properties.

    The sibling of /app-config.js, for stylesheets rather than scripts.
    Category colours are owned by agents/common/categories.py; before this
    existed, CSS had no way to reach them, so feature stylesheets hardcoded
    their own and the app accumulated four different colour schemes for the
    same categories (issue #150). Anything needing a category colour in CSS
    uses var(--cat-<name>) and inherits changes automatically.

    Three properties per category: the colour itself, a pale tint for
    backgrounds, and a darkened ink that is readable as text on that tint.
    """
    from agents.common.categories import CATEGORY_COLORS, CATEGORY_INKS, CATEGORY_TINTS

    lines = [":root {"]
    for cat, color in sorted(CATEGORY_COLORS.items()):
        lines.append(f"    --cat-{cat}: {color};")
        lines.append(f"    --cat-{cat}-tint: {CATEGORY_TINTS[cat]};")
        lines.append(f"    --cat-{cat}-ink: {CATEGORY_INKS[cat]};")
    lines.append("}")
    return Response("\n".join(lines) + "\n", mimetype="text/css")


# Status used for "trip exists but is no longer publicly shared." 410 Gone is
# the right semantic: the resource was here, the owner pulled it. 404 would
# have implied it never existed.
_PRIVATE_TRIP_STATUS = 410


def _trip_not_available_response(link: str, reason: str) -> Response:
    """Render a friendly "this trip isn't available" page.

    Two reasons handled:
      - "missing": the link doesn't match any trip in the DB.
      - "private": a trip with that link exists but isn't public, and the
        viewer isn't logged in as the owner.

    The previous behavior was a bare 404 string, which made shared links
    look broken when in fact the owner had just toggled the trip private.
    """
    is_private = reason == "private"
    title = "This trip isn't public" if is_private else "Trip not found"
    headline = (
        "This trip isn't shared publicly anymore."
        if is_private
        else "We couldn't find a trip at this link."
    )
    detail = (
        "If you're the trip owner, log in and toggle the lock icon on the trip "
        "card to share it again."
        if is_private
        else "The link may be mistyped, or the trip may have been deleted."
    )
    body = render_template(
        "trip-not-available.html",
        nav=get_nav_html(""),
        title=title,
        headline=headline,
        detail=detail,
        link=link,
        is_private=is_private,
    )
    return Response(body, mimetype="text/html", status=_PRIVATE_TRIP_STATUS if is_private else 404)


@pages_bp.get("/")
@pages_bp.get("/index.html")
def home():
    if g.user_id and not g.auth_disabled:
        from agents.trips.in_progress import find_in_progress_trip_link

        # Open the trip the user is on; the Trips nav link still goes to the list.
        current = find_in_progress_trip_link(g.user_id)
        return redirect(f"/{current}" if current else "/trips.html")
    return render_template("home.html", nav=get_nav_html("home"), footer=get_footer_html())


@pages_bp.get("/how-it-works")
def how_it_works():
    return render_template(
        "how-it-works.html", nav=get_nav_html("how-it-works"), footer=get_footer_html()
    )


@pages_bp.get("/privacy")
@pages_bp.get("/privacy.html")
def privacy():
    return render_template("privacy.html", nav=get_nav_html(""))


@pages_bp.get("/google7586afce9aa8c9b1.html")
def google_site_verification():
    return (
        "google-site-verification: google7586afce9aa8c9b1.html",
        200,
        {"Content-Type": "text/html"},
    )


@pages_bp.get("/about")
@pages_bp.get("/about.html")
def about():
    return render_template("about.html", nav=get_nav_html("about"), footer=get_footer_html())


@pages_bp.get("/explore")
@pages_bp.get("/explore.html")
def explore():
    google_maps_api_key = os.environ.get("GOOGLE_MAPS_API_KEY", "")
    return render_template(
        "explore.html", nav=get_nav_html("explore"), google_maps_api_key=google_maps_api_key
    )


@pages_bp.get("/login")
@pages_bp.get("/login.html")
def login():
    # In dev (AUTH_DISABLED=true) every request gets a fake user_id, which
    # would otherwise redirect away from the auth pages and make them
    # unreachable for previewing.
    if g.user_id and not g.auth_disabled:
        return redirect("/")
    return render_template("login.html")


@pages_bp.get("/register")
@pages_bp.get("/register.html")
def register():
    if g.user_id and not g.auth_disabled:
        return redirect("/")
    return render_template("register.html")


@pages_bp.get("/admin")
def admin_dashboard():
    return render_template("admin.html", nav=get_nav_html(""))


@pages_bp.get("/forgot-password")
@pages_bp.get("/forgot-password.html")
def forgot_password():
    return render_template("forgot-password.html")


@pages_bp.get("/reset-password")
@pages_bp.get("/reset-password.html")
def reset_password():
    return render_template("reset-password.html")


@pages_bp.get("/profile")
@require_auth
def profile():
    user = db.get_user_by_id(g.user_id) or {}
    profile_data = db.get_user_profile(g.user_id) or {}
    forwarding_emails = db.get_forwarding_emails(g.user_id)
    style_profile = profile_data.get("style_profile", {})
    quirks = style_profile.get("quirks", "")
    return render_template(
        "profile.html",
        nav=get_nav_html(""),
        samples_text=profile_data.get("writing_samples", "")
        or profile_data.get("samples_preview", ""),
        tone=style_profile.get("tone", ""),
        sentence_style=style_profile.get("sentence_style", ""),
        vocabulary=", ".join(style_profile.get("vocabulary", [])),
        emphasis=style_profile.get("emphasis", ""),
        perspective=style_profile.get("perspective", ""),
        quirks=", ".join(quirks) if isinstance(quirks, list) else quirks,
        rules=style_profile.get("rules", ""),
        user_notes=profile_data.get("user_notes", ""),
        has_profile=bool(style_profile),
        forwarding_emails=forwarding_emails or [],
        username=user.get("username", ""),
        account_email=user.get("email", ""),
    )


@pages_bp.get("/trips")
@pages_bp.get("/trips.html")
@require_auth
def trips():
    user_trips = db.get_user_trips(g.user_id)
    shared_trips = db.get_shared_trips_for_user(g.user_id)
    public_trips = db.get_public_trips(exclude_user_id=g.user_id)
    ctx = generate_trips_page(user_trips, public_trips, shared_trips=shared_trips)
    return render_template("trips.html", **ctx)


@pages_bp.get("/create")
@pages_bp.get("/create.html")
@require_auth
def create():
    return render_template("create.html", nav=get_nav_html(""))


@pages_bp.get("/<path:trip_name>.html")
def trip_html(trip_name: str):
    """Serve trip HTML dynamically from database."""
    if ".." in trip_name:
        return "Forbidden", 403

    link = trip_name
    if link.startswith("trip/"):
        link = link[5:]

    # Reserved page names, let 404 fall through; they have dedicated routes above
    reserved = {"index", "about", "how-it-works", "trips", "login", "register", "create", "explore"}
    if link in reserved:
        return "Not found", 404

    # DB stores links with .html suffix (e.g. "cycling_worlds_sep_2026.html")
    # but the URL route strips it via the /<path:trip_name>.html pattern
    if not link.endswith(".html"):
        link = link + ".html"

    user_id = g.user_id
    trip = None
    owner_id = None  # always defined so we can use it for is_owner check below

    if user_id:
        trip = db.get_trip_by_link(user_id, link)

    if not trip:
        owner_id = db.get_trip_owner(link)
        # Let collaborators view their shared trips even when not public
        if owner_id and user_id and db.can_user_edit_trip(link, user_id):
            trip = db.get_trip_by_link(owner_id, link)

    if not trip:
        if not owner_id:
            owner_id = db.get_trip_owner(link)
        if owner_id and db.is_trip_public(link):
            trip = db.get_trip_by_link(owner_id, link)

    if not trip:
        # Distinguish "trip never existed" from "trip exists but is private now"
        # so a stale shared link gets a friendly explanation, not a hard 404.
        existing_owner = owner_id or db.get_trip_owner(link)
        reason = "private" if existing_owner else "missing"
        return _trip_not_available_response(link, reason)

    # Determine viewer context, used by web_view to render the right header buttons
    is_authenticated = user_id is not None
    trip_owner_id = owner_id or db.get_trip_owner(link)
    is_owner = is_authenticated and (user_id == trip_owner_id)
    can_edit = is_owner or (is_authenticated and db.can_user_edit_trip(link, user_id))

    itinerary_data = trip.get("itinerary_data")
    if not itinerary_data:
        return "Trip has no itinerary data", 404

    # Recommendation trips (ideas-only, no days) render via the recommendation view.
    # The day-by-day view can't show them and its map-status polling would infinite-loop.
    if trip.get("trip_type") == "recommendation":
        ctx = build_recommendation_context(
            trip.get("title", "Recommendations"), itinerary_data, trip_link=link
        )
        return render_template("recommendation.html", **ctx)

    from agents.itinerary.geocoding_worker import (
        _convert_itinerary_data_to_worker_format,
        deserialize_itinerary,
    )
    from agents.itinerary.web_view import ItineraryWebView

    worker_format = _convert_itinerary_data_to_worker_format(itinerary_data, trip.get("title"))
    if not worker_format:
        return "Could not convert trip data", 500

    itinerary = deserialize_itinerary(worker_format)
    map_data = itinerary_data.get("map_data")

    # Self-heal stuck trips: if status was advanced to "ready" but map_data
    # is missing, the trip is in the bad state that previously caused the
    # client-side reload loop. Reset to "pending" and queue a regen so the
    # background worker computes map_data; the page renders with the
    # spinner and JS polling drives a single reload when it flips to
    # ready. No manual /api/admin/retry-geocoding needed.
    if not map_data and trip.get("map_status") == "ready":
        # Use the trip owner's user_id, not the visitor's, the visitor
        # may be anonymous viewing a public trip.
        owner = trip_owner_id or db.get_trip_owner(link)
        if owner:
            db.update_trip_map_status(owner, link, "pending", None)
            geocoding_worker.queue_geocoding(link, itinerary)
            print(f"[SELF-HEAL] Queued regen for stuck trip {link!r}", flush=True)

    # Use the per-trip icon picked by the LLM (cached on the trips page);
    # fall back to "plane" if it hasn't been computed yet.
    card_icon = itinerary_data.get("card_icon") or "plane"
    web_view = ItineraryWebView()
    ctx = web_view.build_context(
        itinerary,
        map_data,
        is_owner=is_owner,
        is_authenticated=is_authenticated,
        trip_link=link,
        card_icon=card_icon,
        can_edit=can_edit,
    )
    return render_template("trip.html", **ctx)


@pages_bp.get("/r/<path:rec_name>.html")
@pages_bp.get("/r/<path:rec_name>")
def recommendation_view(rec_name: str):
    """Public recommendation view, no login required."""
    link = rec_name
    if not link.endswith(".html"):
        link = link + ".html"

    # Find the trip by link (any owner)
    owner_id = db.get_trip_owner(link)
    if owner_id is None:
        return _trip_not_available_response(link, "missing")

    trip = db.get_trip_by_link(owner_id, link)
    if not trip:
        return _trip_not_available_response(link, "missing")

    if not trip.get("is_public"):
        return _trip_not_available_response(link, "private")

    itinerary_data = trip.get("itinerary_data") or {}
    if isinstance(itinerary_data, str):
        import json

        itinerary_data = json.loads(itinerary_data)

    ctx = build_recommendation_context(
        trip.get("title", "Recommendations"), itinerary_data, trip_link=link
    )
    return render_template("recommendation.html", **ctx)


@pages_bp.get("/w/<path:rec_name>.html")
@pages_bp.get("/w/<path:rec_name>")
def writeup_view(rec_name: str):
    """Public write-up view, AI-generated narrative recommendation."""
    link = rec_name
    if not link.endswith(".html"):
        link = link + ".html"

    owner_id = db.get_trip_owner(link)
    if owner_id is None:
        return _trip_not_available_response(link, "missing")

    trip = db.get_trip_by_link(owner_id, link)
    if not trip:
        return _trip_not_available_response(link, "missing")
    if not trip.get("is_public"):
        return _trip_not_available_response(link, "private")

    itinerary_data = trip.get("itinerary_data") or {}
    if isinstance(itinerary_data, str):
        import json

        itinerary_data = json.loads(itinerary_data)

    # Check for cached write-up first
    writeup_text = itinerary_data.get("writeup", "")

    if not writeup_text:
        # Generate on the fly, use owner's style profile if available
        try:
            from agents.trips.writeup import generate_writeup

            style_profile = None
            writing_samples = ""
            owner_profile = db.get_user_profile(owner_id)
            if owner_profile:
                style_profile = owner_profile.get("style_profile")
                writing_samples = owner_profile.get("writing_samples", "")

            writeup_text, included_titles = generate_writeup(
                trip.get("title", "Recommendations"),
                itinerary_data,
                style_profile=style_profile,
                writing_samples=writing_samples,
                trip_type=trip.get("trip_type", "itinerary"),
            )
            # Cache so future visits don't regenerate.
            # No directive here, so clear writeup_titles so Quick Links shows all items.
            itinerary_data["writeup"] = writeup_text
            itinerary_data.pop("writeup_titles", None)
            try:
                db.update_trip_itinerary_data(owner_id, link, itinerary_data)
            except Exception as save_err:
                print(f"[writeup] failed to cache for {link}: {save_err}")
        except Exception as e:
            # Log the actual cause, silently swallowing made debugging painful
            import traceback

            traceback.print_exc()
            writeup_text = f"Write-up generation failed: {e}"

    ctx = build_writeup_context(
        trip.get("title", "Recommendations"),
        writeup_text,
        itinerary_data=itinerary_data,
        trip_link=link,
    )
    return render_template("writeup.html", **ctx)
