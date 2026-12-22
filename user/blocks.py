"""Blokowanie użytkowników. Na razie dotyczy czatu: po blokadzie żadna ze stron nie napisze do drugiej."""
from fastapi import HTTPException, status  # type: ignore
from mysql.connector.errors import IntegrityError  # type: ignore

import db
from user.avatar import avatar_url


def block_user(user_id: str, other_id: str):
    if user_id == other_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "CANNOT_BLOCK_SELF", "message": "Nie możesz zablokować siebie."},
        )
    try:
        with db.cursor() as cursor:
            cursor.execute(
                "INSERT INTO user_blocks (blocker_id, blocked_id, created_at) VALUES (%s, %s, UTC_TIMESTAMP(3))",
                (user_id, other_id),
            )
    except IntegrityError as exc:
        if exc.errno == 1062:
            return  # już zablokowany
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "USER_NOT_FOUND", "message": "Nie znaleziono użytkownika."},
        )


def unblock_user(user_id: str, other_id: str):
    with db.cursor() as cursor:
        cursor.execute("DELETE FROM user_blocks WHERE blocker_id = %s AND blocked_id = %s", (user_id, other_id))


def blocked_users(user_id: str):
    with db.cursor() as cursor:
        cursor.execute(
            "SELECT b.blocked_id, p.username, p.avatar_file_name, b.created_at FROM user_blocks b "
            "LEFT JOIN profiles p ON p.id = b.blocked_id WHERE b.blocker_id = %s ORDER BY b.created_at DESC",
            (user_id,),
        )
        return [
            {"id": uid, "username": username, "avatar_url": avatar_url(file_name), "blocked_at": blocked_at}
            for uid, username, file_name, blocked_at in cursor.fetchall()
        ]
