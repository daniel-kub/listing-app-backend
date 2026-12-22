import db
from user.avatar import avatar_url


def _with_avatar_url(row):
    if row is not None:
        row["avatar_url"] = avatar_url(row.pop("avatar_file_name"))
    return row


def me(user):
    with db.cursor(dictionary=True) as cursor:
        cursor.execute(
            "SELECT u.id, u.email, p.username, p.first_name, p.last_name, c.name AS class_name, "
            "p.avatar_file_name FROM users u "
            "LEFT JOIN profiles p ON p.id = u.id "
            "LEFT JOIN classes c ON c.id = p.class_id WHERE u.id = %s",
            (user["user_id"],),
        )
        return _with_avatar_url(cursor.fetchone())


def my_devices(user):
    with db.cursor() as cursor:
        cursor.execute(
            "SELECT device_type, device_name, id, (id = %s) AS is_this_device, "
            "(revoked_at IS NOT NULL OR expires_at <= UTC_TIMESTAMP(3)) AS is_logged_out, last_used_at "
            "FROM sessions WHERE user_id = %s ORDER BY last_used_at DESC",
            (user["session_id"], user["user_id"]),
        )
        rows = cursor.fetchall()

    return [
        {
            "device_type": device_type,
            "device_name": device_name,
            "id": sid,
            "is_this_device": bool(is_this_device),
            "is_logged_out": bool(is_logged_out),
            "last_used_at": last_used_at,
        }
        for device_type, device_name, sid, is_this_device, is_logged_out, last_used_at in rows
    ]


def public_profile(user_id: str, viewer_id: str):
    """Dane widoczne dla innych użytkowników: bez maila, imienia i nazwiska, sesji i flag konta."""
    with db.cursor(dictionary=True) as cursor:
        cursor.execute(
            "SELECT u.id, u.created_at, p.username, c.name AS class_name, p.avatar_file_name, "
            "EXISTS (SELECT 1 FROM user_blocks b WHERE b.blocker_id = %s AND b.blocked_id = u.id) AS is_blocked "
            "FROM users u LEFT JOIN profiles p ON p.id = u.id "
            "LEFT JOIN classes c ON c.id = p.class_id "
            "WHERE u.id = %s AND u.is_active = 1 AND u.is_banned = 0",
            (viewer_id, user_id),
        )
        profile = _with_avatar_url(cursor.fetchone())
    if profile is not None:
        profile["is_blocked"] = bool(profile["is_blocked"])  # czy ja go zablokowałem
    return profile
