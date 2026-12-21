"""Flask application factory for Libertas."""

from __future__ import annotations

import os
from datetime import timedelta

from flask import Flask, request
from werkzeug.middleware.proxy_fix import ProxyFix

_SESSION_DAYS = int(os.environ.get("SESSION_LIFETIME_DAYS", "90"))


def create_app() -> Flask:
    app = Flask(__name__, static_folder="static", static_url_path="/static")
    app.secret_key = os.environ["SECRET_KEY"]
    app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=_SESSION_DAYS)
    app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)

    from agents.admin.routes import admin_bp
    from agents.auth.routes import auth_bp
    from agents.create.routes import create_bp
    from agents.docs.routes import docs_bp
    from agents.email.routes import email_bp
    from agents.explore.routes import explore_bp
    from agents.import_url.routes import import_url_bp
    from agents.pages.routes import pages_bp
    from agents.trips.routes import trips_bp

    for bp in (
        pages_bp,
        auth_bp,
        trips_bp,
        create_bp,
        explore_bp,
        admin_bp,
        email_bp,
        import_url_bp,
        docs_bp,
    ):
        app.register_blueprint(bp)

    # Run DB migrations (adds new columns if missing)
    import database as db

    db.init_db()

    @app.before_request
    def load_user():
        from flask import g, session

        from agents.common.flask_utils import load_current_user

        load_current_user()

        # Auto-accept any pending collaboration invites for this user's email.
        # Runs once per session by checking a flag we set after the first bind.
        if g.get("user_id") and not session.get("invites_bound"):
            user = db.get_user_by_id(g.user_id)
            if user and user.get("email"):
                db.bind_pending_invites_for_email(g.user_id, user["email"])
            session["invites_bound"] = True

    @app.after_request
    def no_store_dynamic_responses(response):
        """Keep browsers from caching anything that renders live trip data.

        Trip pages, the /r/ and /w/ share links, and every JSON API render
        whatever is in the database right now, and a trip changes constantly
        while it is being edited. None of these routes sent a cache directive,
        which leaves a browser free to apply heuristic caching and serve a
        stale copy: the public view of a trip and the editor could then show
        different times and orderings for the same item.

        Static assets are excluded, they are versioned with ?v= query strings
        and are meant to be cached. Routes that set their own Cache-Control
        keep it.
        """
        if not request.path.startswith("/static/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    return app


if __name__ == "__main__":
    app = create_app()
    port = int(os.environ.get("PORT", 8080))
    debug = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    app.run(host="0.0.0.0", port=port, debug=debug, use_reloader=debug)
