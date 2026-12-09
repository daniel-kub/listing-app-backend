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
        cursor.execute("SELECT device_type, device_name, id, (id = %s) AS if_this_device FROM sessions WHERE user_id = %s",(session_id, user_id))
        rows = cursor.fetchall()
        print(f"Fetched {len(rows)} devices for user {user_id}")
    return [
        {
            "device_type": device_type,
            "device_name": device_name,
            "id": sid,
            "if_this_device": bool(if_this_device),
        }
        for device_type, device_name, sid, if_this_device in rows
    ]
