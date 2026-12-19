
import os
import uuid

from fastapi import HTTPException # pyright: ignore[reportMissingImports]
from pydantic import BaseModel # type: ignore
from google.oauth2 import id_token # type: ignore
from google.auth.transport import requests # type: ignore
from mysql.connector.errors import IntegrityError # type: ignore

import db
from auth.session import create_session

GOOGLE_CLIENT_IDS = [
    value.strip()
    for value in os.environ["GOOGLE_CLIENT_IDS"].split(",")
]



class GoogleLoginRequest(BaseModel):
    id_token: str
    device_name: str | None = None
    device_type: str | None = None



def google_login(data: GoogleLoginRequest, request_user_agent: str | None, request_ip: str | None):
    try:
        google_user = id_token.verify_oauth2_token(
            data.id_token,
            requests.Request(),
        )

        if google_user.get("aud") not in GOOGLE_CLIENT_IDS:
            raise ValueError("Invalid audience")

        if google_user.get("iss") not in (
            "accounts.google.com",
            "https://accounts.google.com",
        ):
            raise ValueError("Invalid issuer")

        if google_user.get("email_verified") is not True:
            raise ValueError("Email not verified")

    except ValueError:
        raise HTTPException(
            status_code=401,
            detail="Nieprawidłowy token Google"
        )

    google_id = google_user["sub"]
    email = google_user["email"]
    user_id = _get_or_create_google_user(google_id, email)
    return create_session(
        user_id, request_user_agent, request_ip,
        device_name=data.device_name,
        device_type=data.device_type,
    )
def _get_or_create_google_user(google_id: str, email: str) -> str:
    with db.cursor() as cursor:
        user_id = _find_google_user(cursor, google_id)
        if user_id is not None:
            return user_id

    user_id = str(uuid.uuid4())
    try:
        with db.cursor(transaction=True) as cursor:
            cursor.execute(
                "INSERT INTO users (id, email, email_verified_at) "
                "VALUES (%s, %s, UTC_TIMESTAMP(3))",
                (user_id, email),
            )
            cursor.execute(
                "INSERT INTO oauth_accounts "
                "(id, user_id, provider, provider_user_id, provider_email) "
                "VALUES (%s, %s, %s, %s, %s)",
                (str(uuid.uuid4()), user_id, "google", google_id, email),
            )
    except IntegrityError as exc:
        if exc.errno != 1062:
            raise
        with db.cursor() as cursor:
            existing_user_id = _find_google_user(cursor, google_id)
            if existing_user_id is not None:
                return existing_user_id
            cursor.execute("SELECT id FROM users WHERE email = %s", (email,))
            if cursor.fetchone() is None:
                raise
        raise HTTPException(
            status_code=409,
            detail="Konto z tym adresem email już istnieje. Zaloguj się dotychczasową metodą.",
        ) from exc
    return user_id


def _find_google_user(cursor, google_id: str) -> str | None:
    cursor.execute(
        "SELECT u.id, u.is_active FROM oauth_accounts AS o "
        "JOIN users AS u ON u.id = o.user_id "
        "WHERE o.provider = %s AND o.provider_user_id = %s",
        ("google", google_id),
    )
    user = cursor.fetchone()
    if user is None:
        return None
    user_id, is_active = user
    if not is_active:
        raise HTTPException(status_code=401, detail="Twoje konto zostało zbanowane")
    return user_id
