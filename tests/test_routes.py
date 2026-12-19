"""Tests for trip and admin route endpoints."""

from __future__ import annotations

# ---------------------------------------------------------------------------
# Trips list
# ---------------------------------------------------------------------------


class TestTripsListRoute:
    def test_returns_trips_list(self, client):
        resp = client.get("/api/trips/list")
        assert resp.status_code == 200
        data = resp.get_json()
        assert "trips" in data
        assert isinstance(data["trips"], list)

    def test_each_trip_has_link_and_title(self, client):
        resp = client.get("/api/trips/list")
        data = resp.get_json()
        for trip in data["trips"]:
            assert "link" in trip
            assert "title" in trip


# ---------------------------------------------------------------------------
# Trip CRUD
# ---------------------------------------------------------------------------


class TestTripCRUD:
    def test_create_trip(self, client):
        import database as db

        resp = client.post(
            "/api/trips/create",
            json={"title": "Test Trip", "days": 3},
        )
        assert resp.status_code == 200
        data = resp.get_json()
        link = data.get("trip", {}).get("link") or data.get("link")
        assert link
        db.delete_trip(1, link)

    def test_create_trip_missing_title(self, client):
        resp = client.post("/api/trips/create", json={"days": 3})
        assert resp.status_code in (400, 200)

    def test_delete_trip(self, client):
        # Create then delete
        resp = client.post(
            "/api/trips/create",
            json={"title": "Delete Me", "days": 1},
        )
        data = resp.get_json()
        link = data.get("trip", {}).get("link") or data.get("link", "")
        resp = client.post("/api/delete-trip", json={"link": link})
        assert resp.status_code == 200

    def test_delete_nonexistent_trip(self, client):
        resp = client.post("/api/delete-trip", json={"link": "nonexistent.html"})
        assert resp.status_code in (200, 400, 404)

    def test_create_notes_trip(self, client):
        import database as db

        resp = client.post(
            "/api/trips/create",
            json={"title": "Lima Notes", "trip_type": "notes"},
        )
        assert resp.status_code == 200
        data = resp.get_json()
        trip = data.get("trip", {})
        link = trip.get("link") or data.get("link")
        assert link
        assert trip.get("trip_type") == "notes"
        # Verify persisted in DB
        saved = db.get_trip_by_link(1, link)
        assert saved is not None
        assert saved.get("trip_type") == "notes"
        db.delete_trip(1, link)

    def test_create_notes_trip_no_dates_required(self, client):
        import database as db

        resp = client.post(
            "/api/trips/create",
            json={"title": "Paris Notes", "trip_type": "notes"},
        )
        assert resp.status_code == 200
        data = resp.get_json()
        trip = data.get("trip", {})
        link = trip.get("link") or data.get("link")
        assert link
        # Notes trips should have no dates
        assert not trip.get("start_date")
        assert not trip.get("end_date")
        db.delete_trip(1, link)


# ---------------------------------------------------------------------------
# Add idea to trip
# ---------------------------------------------------------------------------


class TestAddIdeaToTrip:
    def _create_trip(self, client):
        resp = client.post(
            "/api/trips/create",
            json={"title": "Idea Test Trip", "days": 2},
        )
        data = resp.get_json()
        return data.get("trip", {}).get("link") or data.get("link", "")

    def test_add_idea_success(self, client):
        import database as db

        link = self._create_trip(client)
        try:
            resp = client.post(
                f"/api/trips/{link}/items",
                json={
                    "item": {
                        "title": "Cafe La Trova",
                        "category": "meal",
                        "location": "Miami, FL",
                    }
                },
            )
            assert resp.status_code == 200
            assert resp.get_json().get("success") is True
        finally:
            db.delete_trip(1, link)

    def test_add_idea_stem_link(self, client):
        """Route called with link stem (no .html) should work - this is what copy/move JS sends."""
        import database as db

        link = self._create_trip(client)
        stem = link.replace(".html", "")
        try:
            resp = client.post(
                f"/api/trips/{stem}/items",
                json={"item": {"title": "Stem Link Item", "category": "meal"}},
            )
            assert resp.status_code == 200
            assert resp.get_json().get("success") is True
        finally:
            db.delete_trip(1, link)

    def test_add_idea_no_item(self, client):
        import database as db

        link = self._create_trip(client)
        try:
            resp = client.post(f"/api/trips/{link}/items", json={})
            assert resp.status_code == 400
        finally:
            db.delete_trip(1, link)

    def test_add_idea_no_title(self, client):
        import database as db

        link = self._create_trip(client)
        try:
            resp = client.post(
                f"/api/trips/{link}/items",
                json={"item": {"category": "meal"}},
            )
            assert resp.status_code == 400
        finally:
            db.delete_trip(1, link)


# ---------------------------------------------------------------------------
# Admin endpoints, auth check
# ---------------------------------------------------------------------------


class TestAdminAuth:
    def test_seed_no_key_returns_401(self, client):
        resp = client.post("/api/admin/seed")
        assert resp.status_code == 401

    def test_seed_wrong_key_returns_401(self, client):
        resp = client.post(
            "/api/admin/seed",
            headers={"X-Admin-Key": "wrong"},
        )
        assert resp.status_code == 401

    def test_retry_geocoding_no_key_returns_401(self, client):
        resp = client.post(
            "/api/admin/retry-geocoding",
            json={"link": "test.html"},
        )
        assert resp.status_code == 401

    def test_add_venues_no_key_returns_401(self, client):
        resp = client.post(
            "/api/admin/add-venues",
            json={"venues": []},
        )
        assert resp.status_code == 401

    def test_delete_user_no_key_returns_401(self, client):
        resp = client.post("/api/admin/delete-user", json={"username": "x"})
        assert resp.status_code == 401

    def test_delete_trip_no_key_returns_401(self, client):
        resp = client.post("/api/admin/delete-trip", json={"username": "x", "link": "y.html"})
        assert resp.status_code == 401


# ---------------------------------------------------------------------------
# Admin endpoints, with valid key
# ---------------------------------------------------------------------------


class TestAdminEndpoints:
    HEADERS = {"X-Admin-Key": "test-secret"}

    def test_retry_geocoding_missing_link(self, client):
        resp = client.post(
            "/api/admin/retry-geocoding",
            headers=self.HEADERS,
            json={},
        )
        assert resp.status_code == 400

    def test_retry_geocoding_nonexistent_trip(self, client):
        resp = client.post(
            "/api/admin/retry-geocoding",
            headers=self.HEADERS,
            json={"link": "nonexistent.html"},
        )
        data = resp.get_json()
        assert data.get("success") is False

    def test_add_venues_empty_list(self, client):
        resp = client.post(
            "/api/admin/add-venues",
            headers=self.HEADERS,
            json={"venues": []},
        )
        assert resp.status_code == 400

    def test_add_venues_success(self, client):
        resp = client.post(
            "/api/admin/add-venues",
            headers=self.HEADERS,
            json={
                "venues": [
                    {
                        "name": f"Test Venue {id(self)}",
                        "venue_type": "Restaurant",
                        "city": "Test City",
                        "country": "US",
                    }
                ]
            },
        )
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["added"] == 1

    def test_add_venues_skips_duplicates(self, client):
        venue = {
            "name": "Duplicate Venue ABC",
            "venue_type": "Restaurant",
            "city": "Test City",
            "country": "US",
        }
        # Add once
        client.post(
            "/api/admin/add-venues",
            headers=self.HEADERS,
            json={"venues": [venue]},
        )
        # Add again
        resp = client.post(
            "/api/admin/add-venues",
            headers=self.HEADERS,
            json={"venues": [venue]},
        )
        data = resp.get_json()
        assert data["skipped"] == 1
        assert data["added"] == 0

    def test_delete_user_missing_username(self, client):
        resp = client.post(
            "/api/admin/delete-user",
            headers=self.HEADERS,
            json={},
        )
        assert resp.status_code in (200, 400)
        assert resp.get_json().get("success") is not True

    def test_delete_user_unknown_returns_404(self, client):
        resp = client.post(
            "/api/admin/delete-user",
            headers=self.HEADERS,
            json={"username": "definitely_not_a_real_user_12345"},
        )
        assert resp.status_code == 404

    def test_delete_user_refuses_demo_user(self, client):
        resp = client.post(
            "/api/admin/delete-user",
            headers=self.HEADERS,
            json={"username": "demo"},
        )
        assert resp.status_code == 400
        body = resp.get_json()
        assert body.get("success") is not True

    def test_delete_trip_round_trip(self, client):
        """Create a user + trip, delete via the admin endpoint, verify gone."""
        import database as db

        username = "trip_owner_for_delete"
        link = "doomed_trip_for_admin_delete.html"
        db.delete_user_by_username(username)  # cleanup any prior run

        user_id = db.create_user(username, f"{username}@test.local", "pw1234")
        assert user_id is not None
        db.add_trip(user_id, {"title": "Doomed", "link": link}, {"days": [], "ideas": []})
        assert db.get_trip_by_link(user_id, link) is not None

        try:
            resp = client.post(
                "/api/admin/delete-trip",
                headers=self.HEADERS,
                json={"username": username, "link": link},
            )
            assert resp.status_code == 200
            assert resp.get_json()["success"] is True
            assert db.get_trip_by_link(user_id, link) is None

            # Re-deleting same trip yields 404
            resp = client.post(
                "/api/admin/delete-trip",
                headers=self.HEADERS,
                json={"username": username, "link": link},
            )
            assert resp.status_code == 404
        finally:
            db.delete_user_by_username(username)

    def test_delete_trip_unknown_user(self, client):
        resp = client.post(
            "/api/admin/delete-trip",
            headers=self.HEADERS,
            json={"username": "no_such_user_xyz", "link": "anything.html"},
        )
        assert resp.status_code == 404

    def test_delete_trip_missing_fields(self, client):
        resp = client.post(
            "/api/admin/delete-trip",
            headers=self.HEADERS,
            json={"username": "x"},  # no link
        )
        assert resp.get_json().get("success") is not True

    def test_delete_user_round_trip(self, client):
        """Create a throw-away user, delete it via the admin endpoint,
        verify it's gone. Also confirms FK CASCADE wipes the user's trips."""
        import database as db

        username = "deleteme_round_trip"
        # Clean up first in case a prior failed run left it behind
        db.delete_user_by_username(username)

        user_id = db.create_user(username, f"{username}@test.local", "pw1234")
        assert user_id is not None

        # Create a trip owned by this user, must vanish on cascade delete
        link = "delete_round_trip_test.html"
        db.add_trip(user_id, {"title": "Doomed Trip", "link": link}, {"days": [], "ideas": []})
        assert db.get_trip_by_link(user_id, link) is not None

        try:
            resp = client.post(
                "/api/admin/delete-user",
                headers=self.HEADERS,
                json={"username": username},
            )
            assert resp.status_code == 200
            assert resp.get_json()["success"] is True

            # User and their trip should both be gone
            assert db.get_user_by_username(username) is None
            assert db.get_trip_by_link(user_id, link) is None
        finally:
            # Defensive: in case the test failed mid-way
            db.delete_user_by_username(username)


# ---------------------------------------------------------------------------
# Explore page
# ---------------------------------------------------------------------------


class TestExplorePage:
    def test_explore_page_loads(self, client):
        resp = client.get("/explore.html")
        assert resp.status_code == 200
        assert b"Explore" in resp.data

    def test_explore_chat_no_message(self, client):
        resp = client.post(
            "/api/explore/chat",
            json={"history": []},
        )
        # Should handle gracefully (400 or empty response)
        assert resp.status_code in (200, 400)


# ---------------------------------------------------------------------------
# Venue database operations
# ---------------------------------------------------------------------------


class TestVenueDB:
    def test_search_venues(self):
        import database as db

        results = db.search_venues("restaurant")
        assert isinstance(results, list)

    def test_find_venue_by_name_and_city(self):
        import database as db

        # Add a venue first
        db.add_venue(
            {
                "name": "Find Me Cafe",
                "venue_type": "Cafe",
                "city": "Testville",
                "country": "US",
            }
        )
        result = db.find_venue_by_name_and_city("Find Me Cafe", "Testville")
        assert result is not None
        assert result["name"] == "Find Me Cafe"

    def test_find_nonexistent_venue(self):
        import database as db

        result = db.find_venue_by_name_and_city("No Such Place", "Nowhere")
        assert result is None


class TestCacheHeaders:
    """Dynamic responses must not be cached by the browser.

    Trip pages and the JSON APIs render whatever is in the database at that
    moment, and a trip changes constantly while it is being edited. These
    routes previously sent no cache directive at all, which lets a browser
    apply heuristic caching and serve a stale copy: the public view of a trip
    and the editor could then disagree about the same item's time and
    position. Static assets are excluded on purpose, they are versioned with
    ?v= query strings and are meant to be cached.
    """

    def test_html_page_is_not_cached(self, client):
        resp = client.get("/")
        assert resp.headers.get("Cache-Control") == "no-store", (
            "HTML pages render live data and must send no-store; without a "
            "cache directive a mobile browser may show a stale trip"
        )

    def test_json_api_is_not_cached(self, client):
        resp = client.get("/api/trips/list")
        assert resp.headers.get("Cache-Control") == "no-store", (
            "trip JSON must send no-store, the editor reads it to build its "
            "in-memory copy and a cached response desyncs it from the database"
        )

    def test_static_assets_keep_their_caching(self, client):
        resp = client.get("/static/js/main.js")
        assert resp.headers.get("Cache-Control") != "no-store", (
            "static assets are versioned with ?v= query strings and should "
            "stay cacheable; blanket no-store would refetch them every page load"
        )


# ---------------------------------------------------------------------------
# Merge trips
# ---------------------------------------------------------------------------


class TestMergeTrips:
    def _create(self, client, title):
        resp = client.post("/api/trips/create", json={"title": title, "days": 1})
        data = resp.get_json()
        link = data.get("trip", {}).get("link") or data.get("link", "")
        return link

    def test_merge_copy_transfers_items(self, client):
        import database as db

        src = self._create(client, "Merge Source Trip")
        dst = self._create(client, "Merge Dest Trip")
        try:
            # Add an item to source
            idata = db.get_trip_by_link(1, src).get("itinerary_data") or {}
            idata["days"] = [{"items": [{"title": "Eiffel Tower", "category": "attraction"}]}]
            db.update_trip_itinerary_data(1, src, idata)

            resp = client.post(
                "/api/trips/merge",
                json={"source_link": src, "target_link": dst, "action": "copy"},
            )
            assert resp.status_code == 200
            data = resp.get_json()
            assert data["added"] >= 1
            assert data["deleted_source"] is False

            # Source trip still exists
            assert db.get_trip_by_link(1, src) is not None
        finally:
            db.delete_trip(1, src)
            db.delete_trip(1, dst)

    def test_merge_move_deletes_source(self, client):
        import database as db

        src = self._create(client, "Move Source Trip")
        dst = self._create(client, "Move Dest Trip")
        try:
            idata = db.get_trip_by_link(1, src).get("itinerary_data") or {}
            idata["days"] = [{"items": [{"title": "Louvre", "category": "attraction"}]}]
            db.update_trip_itinerary_data(1, src, idata)

            resp = client.post(
                "/api/trips/merge",
                json={"source_link": src, "target_link": dst, "action": "move"},
            )
            assert resp.status_code == 200
            data = resp.get_json()
            assert data["deleted_source"] is True

            # Source trip is gone
            assert db.get_trip_by_link(1, src) is None
            src = None  # don't try to delete in finally
        finally:
            if src:
                db.delete_trip(1, src)
            db.delete_trip(1, dst)

    def test_merge_same_trip_rejected(self, client):
        import database as db

        src = self._create(client, "Same Trip Merge Test")
        try:
            resp = client.post(
                "/api/trips/merge",
                json={"source_link": src, "target_link": src, "action": "copy"},
            )
            assert resp.status_code == 400
        finally:
            db.delete_trip(1, src)

    def test_merge_with_dates_preserves_target_start_date_when_days_lack_date_field(self, client):
        """Merging with_dates must not reset target start_date when target days only have day_number.

        The source's Jan 20 overlaps with target day 5 (Jan 16+4), so both items land on the
        same date slot: 16 days total (not 17), and start_date stays Jan 16.
        """
        import database as db

        src = self._create(client, "Flight Receipt Trip")
        dst = self._create(client, "Jan 16-31 Trip")
        try:
            src_idata = db.get_trip_by_link(1, src).get("itinerary_data") or {}
            src_idata["start_date"] = "2027-01-20"
            src_idata["end_date"] = "2027-01-20"
            src_idata["days"] = [
                {
                    "day_number": 1,
                    "date": "2027-01-20",
                    "items": [{"title": "Flight to India", "category": "flight"}],
                }
            ]
            db.update_trip_itinerary_data(1, src, src_idata)

            dst_idata = db.get_trip_by_link(1, dst).get("itinerary_data") or {}
            dst_idata["start_date"] = "2027-01-16"
            dst_idata["end_date"] = "2027-01-31"
            dst_idata["days"] = [
                {
                    "day_number": i + 1,
                    "items": [{"title": f"Day {i + 1} activity", "category": "activity"}],
                }
                for i in range(16)
            ]
            db.update_trip_itinerary_data(1, dst, dst_idata)

            resp = client.post(
                "/api/trips/merge",
                json={
                    "source_link": src,
                    "target_link": dst,
                    "action": "copy",
                    "mode": "with_dates",
                },
            )
            assert resp.status_code == 200

            merged = db.get_trip_by_link(1, dst).get("itinerary_data") or {}
            assert merged.get("start_date") == "2027-01-16", (
                f"start_date was reset: {merged.get('start_date')}"
            )
            # Source Jan 20 merges with target's day 5 (also Jan 20): still 16 unique date slots.
            assert len(merged.get("days", [])) == 16

            # The Jan 20 slot must contain both the original activity and the flight.
            jan20 = next((d for d in merged["days"] if d.get("date") == "2027-01-20"), None)
            assert jan20 is not None, "Jan 20 slot missing"
            titles = [it["title"] for it in jan20.get("items", [])]
            assert "Flight to India" in titles
            assert "Day 5 activity" in titles
        finally:
            db.delete_trip(1, src)
            db.delete_trip(1, dst)

    def test_merge_with_dates_preserves_start_date_when_itinerary_lacks_start_date(self, client):
        """Merging with_dates must not reset start_date when itinerary_data lacks start_date
        but the trips table dates column has the correct range."""
        import database as db

        src = self._create(client, "Flight Receipt No Start Date")
        dst = self._create(client, "Jan 16-31 Trip No IData Start")
        try:
            src_idata = db.get_trip_by_link(1, src).get("itinerary_data") or {}
            src_idata["start_date"] = "2027-01-20"
            src_idata["end_date"] = "2027-01-20"
            src_idata["days"] = [
                {
                    "day_number": 1,
                    "date": "2027-01-20",
                    "items": [{"title": "Flight YUL-MSP", "category": "flight"}],
                }
            ]
            db.update_trip_itinerary_data(1, src, src_idata)

            # Target: days have day_number but NO date, and itinerary_data has no start_date.
            # The trips table dates column is the only source of truth for the start.
            dst_idata = db.get_trip_by_link(1, dst).get("itinerary_data") or {}
            dst_idata.pop("start_date", None)
            dst_idata.pop("end_date", None)
            dst_idata["days"] = [
                {
                    "day_number": i + 1,
                    "items": [{"title": f"Day {i + 1} activity", "category": "activity"}],
                }
                for i in range(16)
            ]
            db.update_trip_itinerary_data(1, dst, dst_idata)
            # Set the trips-table dates column so the fallback parser can read it.
            db.update_trip(1, dst, {"dates": "2027-01-16 - 2027-01-31"})

            resp = client.post(
                "/api/trips/merge",
                json={
                    "source_link": src,
                    "target_link": dst,
                    "action": "copy",
                    "mode": "with_dates",
                },
            )
            assert resp.status_code == 200

            merged = db.get_trip_by_link(1, dst).get("itinerary_data") or {}
            assert merged.get("start_date") == "2027-01-16", (
                f"start_date was reset: {merged.get('start_date')}"
            )
            # Source Jan 20 overlaps with target day 5 (Jan 20): 16 unique slots.
            assert len(merged.get("days", [])) == 16
        finally:
            db.delete_trip(1, src)
            db.delete_trip(1, dst)

    def test_merge_with_dates_non_overlapping_extends_trip(self, client):
        """Merging with_dates when source dates fall outside target range adds new day slots."""
        import database as db

        src = self._create(client, "Post-Trip Flight Feb")
        dst = self._create(client, "Jan 16-31 Main Trip")
        try:
            src_idata = db.get_trip_by_link(1, src).get("itinerary_data") or {}
            src_idata["start_date"] = "2027-02-05"
            src_idata["end_date"] = "2027-02-05"
            src_idata["days"] = [
                {
                    "day_number": 1,
                    "date": "2027-02-05",
                    "items": [{"title": "Return flight", "category": "flight"}],
                }
            ]
            db.update_trip_itinerary_data(1, src, src_idata)

            dst_idata = db.get_trip_by_link(1, dst).get("itinerary_data") or {}
            dst_idata["start_date"] = "2027-01-16"
            dst_idata["end_date"] = "2027-01-31"
            dst_idata["days"] = [
                {"day_number": i + 1, "date": f"2027-01-{16 + i:02d}", "items": []}
                for i in range(16)
            ]
            db.update_trip_itinerary_data(1, dst, dst_idata)

            resp = client.post(
                "/api/trips/merge",
                json={
                    "source_link": src,
                    "target_link": dst,
                    "action": "copy",
                    "mode": "with_dates",
                },
            )
            assert resp.status_code == 200

            merged = db.get_trip_by_link(1, dst).get("itinerary_data") or {}
            assert merged.get("start_date") == "2027-01-16"
            assert merged.get("end_date") == "2027-02-05"
            assert len(merged.get("days", [])) == 17
        finally:
            db.delete_trip(1, src)
            db.delete_trip(1, dst)

    def test_merge_invalid_action_rejected(self, client):
        import database as db

        src = self._create(client, "Invalid Action Source")
        dst = self._create(client, "Invalid Action Dest")
        try:
            resp = client.post(
                "/api/trips/merge",
                json={"source_link": src, "target_link": dst, "action": "teleport"},
            )
            assert resp.status_code == 400
        finally:
            db.delete_trip(1, src)
            db.delete_trip(1, dst)
