"""Zarządzanie użytkownikami z panelu administracyjnego (`/api/admin/users`)."""
import uuid
from typing import Annotated, Literal

from fastapi import BackgroundTasks, HTTPException, status  # type: ignore
from mysql.connector.errors import IntegrityError  # type: ignore
from pydantic import BaseModel, EmailStr, Field, StringConstraints  # type: ignore

import db
from auth.session import revoke_all_sessions
from message.email import account_created_email
from user.avatar import avatar_url
from user.profile import PersonName, Username

MAX_PAGE_SIZE = 100

# Stany, które może nadać admin. `uncreated_account` oznacza brak profilu, więc nie da się go nadać.
AssignableState = Literal["unverified", "verified", "admin"]


class UserQuery(BaseModel):
    limit: int = Field(default=20, ge=1, le=MAX_PAGE_SIZE)
    offset: int = Field(default=0, ge=0, le=1_000_000)
    # Każde słowo musi wystąpić w mailu, nicku, imieniu albo nazwisku.
    q: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] | None = None
    state: Literal["uncreated_account", "unverified", "verified", "admin"] | None = None
    banned: bool | None = None


class CreateUserData(BaseModel):
    email: EmailStr
    username: Username
    first_name: PersonName
    last_name: PersonName
    class_id: int | None = Field(default=None, gt=0)  # np. nauczyciel nie ma klasy
    state: AssignableState = "verified"


class UserStateData(BaseModel):
    state: AssignableState


def _error(http_status: int, code: str, message: str):
    return HTTPException(status_code=http_status, detail={"code": code, "message": message})


def _not_found():
    return _error(status.HTTP_404_NOT_FOUND, "USER_NOT_FOUND", "Nie znaleziono użytkownika.")


def _forbid_self(admin_id: str, user_id: str):
    # Dzięki temu admin nie odetnie sam siebie od panelu.
    if admin_id == user_id:
        raise _error(
            status.HTTP_409_CONFLICT, "CANNOT_MODIFY_SELF", "Nie możesz wykonać tej operacji na własnym koncie."
        )


_USER_COLUMNS = (
    "u.id, u.email, u.state, u.is_active, u.is_banned, u.created_at, "
    "p.username, p.first_name, p.last_name, p.class_id, c.name AS class_name, p.avatar_file_name "
    "FROM users u LEFT JOIN profiles p ON p.id = u.id LEFT JOIN classes c ON c.id = p.class_id"
)


def _user(row: dict) -> dict:
    row["avatar_url"] = avatar_url(row.pop("avatar_file_name"))
    row["is_active"] = bool(row["is_active"])
    row["is_banned"] = bool(row["is_banned"])
    return row


def list_users(query: UserQuery):
    conditions, params = ["TRUE"], []
    if query.state is not None:
        conditions.append("u.state = %s")
        params.append(query.state)
    if query.banned is not None:
        conditions.append("u.is_banned = %s")
        params.append(query.banned)
    for word in (query.q or "").split():
        # Kolacja nie zrównuje „ł” z „l” (tak samo jak w listing/browse.py).
        word = word.lower().replace("ł", "l")
        word = word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        conditions.append(
            "REPLACE(LOWER(CONCAT_WS(' ', u.email, p.username, p.first_name, p.last_name)), 'ł', 'l') LIKE %s"
        )
        params.append(f"%{word}%")

    with db.cursor(dictionary=True) as cursor:
        cursor.execute(
            f"SELECT {_USER_COLUMNS} WHERE {' AND '.join(conditions)} "
            "ORDER BY u.created_at DESC, u.id DESC LIMIT %s OFFSET %s",
            (*params, query.limit + 1, query.offset),  # +1: czy jest następna strona
        )
        rows = cursor.fetchall()
    return {
        "items": [_user(row) for row in rows[:query.limit]],
        "next_offset": query.offset + query.limit if len(rows) > query.limit else None,
    }


def get_user(user_id: str):
    with db.cursor(dictionary=True) as cursor:
        cursor.execute(f"SELECT {_USER_COLUMNS} WHERE u.id = %s", (user_id,))
        row = cursor.fetchone()
        if row is None:
            raise _not_found()
        cursor.execute(
            "SELECT provider, provider_email FROM oauth_accounts WHERE user_id = %s ORDER BY provider",
            (user_id,),
        )
        oauth_accounts = cursor.fetchall()
        cursor.execute(
            "SELECT (SELECT COUNT(*) FROM listings WHERE user_id = %s) AS listing_count, "
            "(SELECT COUNT(*) FROM sessions WHERE user_id = %s AND revoked_at IS NULL "
            " AND expires_at > UTC_TIMESTAMP(3)) AS active_sessions",
            (user_id, user_id),
        )
        counts = cursor.fetchone()
    return {**_user(row), **counts, "oauth_accounts": oauth_accounts}


def create_user(data: CreateUserData, background_task: BackgroundTasks):
    """Zakłada konto razem z profilem, bez hasła.

    Hasło ustawia sam właściciel przez reset hasła (kod z maila potwierdza też adres i ustawia
    `is_active`), więc admin nigdy go nie zna, a literówka w mailu nie daje działającego konta.
    """
    user_id = str(uuid.uuid4())
    try:
        with db.cursor(transaction=True) as cursor:
            if data.class_id is not None:
                cursor.execute("SELECT 1 FROM classes WHERE id = %s", (data.class_id,))
                if cursor.fetchone() is None:
                    raise _error(
                        status.HTTP_422_UNPROCESSABLE_CONTENT, "CLASS_NOT_FOUND", "Wybrana klasa nie istnieje."
                    )
            cursor.execute(
                "INSERT INTO users (id, email, state) VALUES (%s, %s, %s)", (user_id, data.email, data.state)
            )
            cursor.execute(
                "INSERT INTO profiles (id, username, first_name, last_name, class_id) "
                "VALUES (%s, %s, %s, %s, %s)",
                (user_id, data.username, data.first_name, data.last_name, data.class_id),
            )
    except IntegrityError as exc:
        if exc.errno != 1062:
            raise
        if "uq_users_email" in exc.msg:
            raise _error(status.HTTP_409_CONFLICT, "EMAIL_TAKEN", "Konto z tym adresem e-mail już istnieje.")
        raise _error(status.HTTP_409_CONFLICT, "USERNAME_TAKEN", "Ta nazwa użytkownika jest już zajęta.")

    background_task.add_task(account_created_email, data.email)
    return get_user(user_id)


def set_user_state(admin_id: str, user_id: str, state: str):
    """Weryfikacja (`verified`), jej cofnięcie (`unverified`) oraz nadanie i odebranie roli admina."""
    _forbid_self(admin_id, user_id)
    with db.cursor(transaction=True) as cursor:
        cursor.execute(
            "SELECT p.id FROM users u LEFT JOIN profiles p ON p.id = u.id WHERE u.id = %s FOR UPDATE",
            (user_id,),
        )
        row = cursor.fetchone()
        if row is None:
            raise _not_found()
        # Bez profilu konto musi zostać w `uncreated_account`, inaczej użytkownik już go nie założy.
        if row[0] is None:
            raise _error(
                status.HTTP_409_CONFLICT, "PROFILE_NOT_CREATED", "Użytkownik nie uzupełnił jeszcze profilu."
            )
        cursor.execute("UPDATE users SET state = %s WHERE id = %s", (state, user_id))
    return get_user(user_id)


def _lock_user(cursor, user_id: str):
    cursor.execute("SELECT 1 FROM users WHERE id = %s FOR UPDATE", (user_id,))
    if cursor.fetchone() is None:
        raise _not_found()


def ban_user(admin_id: str, user_id: str):
    _forbid_self(admin_id, user_id)
    with db.cursor(transaction=True) as cursor:
        _lock_user(cursor, user_id)
        cursor.execute("UPDATE users SET is_banned = 1 WHERE id = %s", (user_id,))
        # Bez tego stare sesje ożyłyby po zdjęciu bana.
        revoke_all_sessions(cursor, user_id)


def unban_user(user_id: str):
    with db.cursor(transaction=True) as cursor:
        _lock_user(cursor, user_id)
        cursor.execute("UPDATE users SET is_banned = 0 WHERE id = %s", (user_id,))


def logout_user(user_id: str):
    with db.cursor(transaction=True) as cursor:
        _lock_user(cursor, user_id)
        revoke_all_sessions(cursor, user_id)
