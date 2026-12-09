import db
from fastapi import HTTPException
def me(user):
    with db.cursor() as cursor:
        cursor.execute("SELECT email from users WHERE id = %s", (user["user_id"],))
        return cursor.fetchone()
def my_devices(user):
    user_id=user['user_id']
    session_id=user['session_id']
    with db.cursor() as cursor:
        cursor.execute("SELECT device_type, device_name, id, (id = %s) AS is_this_device, revoked_at FROM sessions WHERE user_id = %s",(session_id, user_id))
        rows = cursor.fetchall()
    return [
        {
            "device_type": device_type,
            "device_name": device_name,
            "id": sid,
            "is_this_device": bool(is_this_device),
            "is_logged_out": bool(revoked_at)
        }
        for device_type, device_name, sid, is_this_device, revoked_at in rows
    ]
