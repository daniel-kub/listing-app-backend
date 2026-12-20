import db


def me(user):
    with db.cursor(dictionary=True) as cursor:
        cursor.execute("SELECT id, email FROM users WHERE id = %s", (user["user_id"],))
        return cursor.fetchone()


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


def public_profile(user_id: str):
    """Dane widoczne dla innych użytkowników: bez maila, sesji i flag konta."""
    with db.cursor(dictionary=True) as cursor:
        cursor.execute(
            "SELECT id, created_at FROM users WHERE id = %s AND is_active = 1 AND is_banned = 0",
            (user_id,),
        )
        return cursor.fetchone()
