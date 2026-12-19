import db


def me(user):
    with db.cursor(dictionary=True) as cursor:
        cursor.execute("SELECT id, email FROM users WHERE id = %s", (user["user_id"],))
        return cursor.fetchone()


def my_devices(user):
    with db.cursor() as cursor:
        cursor.execute(
            "SELECT device_type, device_name, id, (id = %s) AS is_this_device, revoked_at, last_used_at "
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
            "is_logged_out": revoked_at is not None,
            "last_used_at": last_used_at,
        }
        for device_type, device_name, sid, is_this_device, revoked_at, last_used_at in rows
    ]
