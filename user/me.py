import db
def me(user):
    id = user["user_id"]
    cursor = db.connection.cursor()
    sql="SELECT email from users WHERE id = %s"
    cursor.execute(sql,(id,))
    result = cursor.fetchone()
    return result
def my_devices(user):
    user_id=user['user_id']
    session_id=user['session_id']
    cursor = db.connection.cursor()
    try:
        cursor.execute("SELECT device_type, device_name, id, (id = %s) AS if_this_device FROM sessions WHERE user_id = %s",(session_id, user_id))
        rows = cursor.fetchall()
    finally:
        cursor.close()

    return [
        {
            "device_type": device_type,
            "device_name": device_name,
            "id": sid,
            "if_this_device": bool(if_this_device),
        }
        for device_type, device_name, sid, if_this_device in rows
    ]