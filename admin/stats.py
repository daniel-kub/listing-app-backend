"""Liczniki na stronę główną panelu administracyjnego."""
import db

_USER_STATES = ("uncreated_account", "unverified", "verified", "admin")
_LISTING_STATUSES = ("pending", "processing", "accepted", "rejected")


def stats():
    with db.cursor() as cursor:
        cursor.execute("SELECT state, COUNT(*) FROM users GROUP BY state")
        users = dict(cursor.fetchall())
        cursor.execute("SELECT COUNT(*) FROM users WHERE is_banned = 1")
        (banned,) = cursor.fetchone()
        cursor.execute("SELECT verification_status, COUNT(*) FROM listings GROUP BY verification_status")
        listings = dict(cursor.fetchall())
        cursor.execute("SELECT COUNT(*) FROM reports WHERE status = 'open'")
        (open_reports,) = cursor.fetchone()
    return {
        "users": {state: users.get(state, 0) for state in _USER_STATES},
        "banned_users": banned,
        "open_reports": open_reports,
        "listings": {status: listings.get(status, 0) for status in _LISTING_STATUSES},
    }
