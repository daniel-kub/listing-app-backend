from typing import Annotated

from fastapi import HTTPException, status  # type: ignore
from mysql.connector.errors import IntegrityError  # type: ignore
from pydantic import BaseModel, Field, StringConstraints  # type: ignore

import os
import db

# Nick: litery, cyfry, "_", "." i "-"; unikalność sprawdza baza (collation
# utf8mb4_unicode_ci, więc "Jan" i "jan" to ten sam nick).
Username = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=3, max_length=50, pattern=r"^[A-Za-z0-9_.\-]+$"),
]
PersonName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class CreateProfileData(BaseModel):
    username: Username
    first_name: PersonName
    last_name: PersonName
    class_id: int = Field(gt=0)
    # TODO: opcjonalne zdjęcie profilowe. Zapomniałem o nim wspomnieć przy
    # projektowaniu bazy, więc w tabeli `profiles` nie ma na nie kolumny
    # (np. `avatar_file_name VARCHAR(255) NULL`). Do dopisania razem z uploadem plików.


def _conflict(code: str, message: str):
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": code, "message": message})


def list_classes():
    with db.cursor(dictionary=True) as cursor:
        cursor.execute("SELECT id, name FROM classes ORDER BY name")
        return cursor.fetchall()


def create_profile(user_id: str, data: CreateProfileData):
    """Zakłada profil i przestawia konto z `uncreated_account` na `unverified`.

    `unverified` = tożsamość (imię, nazwisko, klasa) czeka na potwierdzenie,
    więc po tym kroku get_current_user nadal zwraca 403 ACCOUNT_NOT_VERIFIED.
    """
    try:
        with db.cursor(transaction=True) as cursor:
            # Blokada wiersza: dwa równoległe żądania nie założą dwóch profili.
            cursor.execute("SELECT state FROM users WHERE id = %s FOR UPDATE", (user_id,))
            row = cursor.fetchone()
            if row is None or row[0] != "uncreated_account":
                raise _conflict("PROFILE_EXISTS", "Profil został już utworzony.")

            cursor.execute("SELECT 1 FROM classes WHERE id = %s", (data.class_id,))
            if cursor.fetchone() is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail={"code": "CLASS_NOT_FOUND", "message": "Wybrana klasa nie istnieje."},
                )

            cursor.execute(
                "INSERT INTO profiles (id, username, first_name, last_name, class_id) "
                "VALUES (%s, %s, %s, %s, %s)",
                (user_id, data.username, data.first_name, data.last_name, data.class_id),
            )

            cursor.execute("SELECT 1 FROM users WHERE id = %s AND email LIKE %s",(user_id, f"%@{os.environ.get('EMAIL_WITH_AUTO_VERIFY')}"))
            if not cursor.fetchone():
                cursor.execute("SELECT 1 From oauth_accounts WHERE user_id = %s and provider = %s", (user_id, os.environ.get('OAUTH_PROVIDER')))
                if not cursor.fetchone():
                    print("EMAIL_WITH_AUTO_VERIFY matched and no oauth_account found, skipping auto-verify")
                    cursor.execute("UPDATE users SET state = 'unverified' WHERE id = %s", (user_id,))
                else:
                    print("EMAIL_WITH_AUTO_VERIFY not found, but oauth_account found, using auto-verify")
                    cursor.execute("UPDATE users SET state = 'verified' WHERE id = %s", (user_id,))
            else:
                print("EMAIL_WITH_AUTO_VERIFY matched, auto-verifying user")
                cursor.execute("UPDATE users SET state = 'verified' WHERE id = %s", (user_id,))
    except IntegrityError as exc:
        if exc.errno != 1062:
            raise
        raise _conflict("USERNAME_TAKEN", "Ta nazwa użytkownika jest już zajęta.")

    return {
        "id": user_id,
        "username": data.username,
        "first_name": data.first_name,
        "last_name": data.last_name,
        "class_id": data.class_id,
        "state": "unverified",
    }
