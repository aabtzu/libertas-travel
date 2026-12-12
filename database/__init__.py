"""Database package, re-exports all public functions for backward-compatible imports.

All callers use `import database as db` or `from database import X`, so this
__init__.py must expose the full public API that database.py previously provided.
"""

from database.assets import (  # noqa: F401
    delete_asset,
    get_asset_by_id,
    get_assets_for_trip,
    get_extracted_texts_for_trip,
    save_asset,
)
from database.collaborators import (  # noqa: F401
    accept_invite,
    bind_pending_invites_for_email,
    can_user_edit_trip,
    get_collaborators_for_trip,
    get_invite_by_token,
    get_shared_trips_for_user,
    grant_edit_access,
    invite_collaborator,
    is_collaborator,
    leave_trip,
    remove_collaborator,
)
from database.connection import (  # noqa: F401
    DATABASE_URL,
    HAS_POSTGRES,
    USE_POSTGRES,
    get_connection,
    get_db,
    init_db,
)
from database.drafts import (  # noqa: F401
    add_item_to_trip,
    create_draft_trip,
    get_draft_trips,
    publish_draft,
    update_trip_itinerary_data,
)
from database.sharing import (  # noqa: F401
    copy_trip_by_link,
    copy_trip_to_user,
    get_public_trips,
    is_trip_public,
    set_trip_public,
    share_trip_with_all,
)
from database.token_usage import (  # noqa: F401
    get_all_usage_summary,
    get_daily_usage,
    log_token_usage,
)
from database.trips import (  # noqa: F401
    add_trip,
    delete_trip,
    get_pending_geocoding_trips,
    get_published_trips_with_dates,
    get_trip_by_link,
    get_trip_heartbeat,
    get_trip_owner,
    get_user_trips,
    set_trip_archived,
    transfer_trip_ownership,
    update_trip,
    update_trip_map_status,
)
from database.users import (  # noqa: F401
    add_forwarding_email,
    authenticate_user,
    create_user,
    delete_user_by_username,
    email_exists,
    ensure_demo_user,
    get_all_users,
    get_forwarding_emails,
    get_user_by_email,
    get_user_by_id,
    get_user_by_username,
    get_user_profile,
    hash_password,
    remove_forwarding_email,
    set_user_email,
    set_user_profile,
    username_exists,
    verify_password,
)
from database.venues import (  # noqa: F401
    add_venue,
    delete_venue_by_name_and_city,
    find_venue_by_name_and_city,
    flexible_venue_search,
    get_all_venues,
    get_venue_by_id,
    get_venue_count,
    get_venue_stats,
    import_venues_from_csv,
    search_venues,
    update_venue_coordinates,
)
