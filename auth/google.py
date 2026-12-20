import uuid

from fastapi import HTTPException  # type: ignore
from google.auth.transport import requests  # type: ignore
from google.oauth2 import id_token  # type: ignore
from mysql.connector.errors import IntegrityError  # type: ignore
from pydantic import BaseModel  # type: ignore

import config
import db
from auth.session import create_session


class GoogleLoginRequest(BaseModel):
    id_token: str
    device_name: str | None = None
    device_type: str | None = None


def google_login(data: GoogleLoginRequest, request_user_agent: str | None, request_ip: str | None):
    try:
        google_user = id_token.verify_oauth2_token(data.id_token, requests.Request())

        if google_user.get("aud") not in config.GOOGLE_CLIENT_IDS:
            raise ValueError("Invalid audience")
        if google_user.get("iss") not in ("accounts.google.com", "https://accounts.google.com"):
            raise ValueError("Invalid issuer")
        if google_user.get("email_verified") is not True:
            raise ValueError("Email not verified")
    except ValueError:
        raise HTTPException(status_code=401, detail="Nieprawidłowy token Google")

    user_id = _get_or_create_google_user(google_user["sub"], google_user["email"])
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

    try:
        with db.cursor(transaction=True) as cursor:
            cursor.execute(
                "SELECT id, email_verified_at, is_banned FROM users WHERE email = %s FOR UPDATE",
                (email,),
            )
            existing = cursor.fetchone()

            if existing is not None and existing[2]:
                raise HTTPException(status_code=403, detail="Twoje konto zostało zbanowane")
            if existing is None:
                user_id = str(uuid.uuid4())
                cursor.execute(
                    "INSERT INTO users (id, email, email_verified_at, is_active) "
                    "VALUES (%s, %s, UTC_TIMESTAMP(3), 1)",
                    (user_id, email),
                )
            elif existing[1] is None:
                # Niezweryfikowane konto z tym mailem mógł założyć ktokolwiek
                # (np. żeby zablokować właścicielowi logowanie przez Google).
                # Google potwierdził, że to właściciel adresu, więc przejmuje konto,
                # a hasło ustawione przez nieznaną osobę jest kasowane.
                user_id = existing[0]
                cursor.execute(
                    "UPDATE users SET password_hash = NULL, email_verified_at = UTC_TIMESTAMP(3), "
                    "is_active = 1 WHERE id = %s",
                    (user_id,),
                )
                cursor.execute(
                    "UPDATE otp_codes SET used_at = UTC_TIMESTAMP(3) WHERE user_id = %s AND used_at IS NULL",
                    (user_id,),
                )
            else:
                raise HTTPException(
                    status_code=409,
                    detail="Konto z tym adresem email już istnieje. Zaloguj się dotychczasową metodą.",
                )

            cursor.execute(
                "INSERT INTO oauth_accounts (id, user_id, provider, provider_user_id, provider_email) "
                "VALUES (%s, %s, %s, %s, %s)",
                (str(uuid.uuid4()), user_id, "google", google_id, email),
            )
    except IntegrityError as exc:
        if exc.errno != 1062:
            raise
        # Równoległe pierwsze logowanie tym samym kontem Google.
        with db.cursor() as cursor:
            user_id = _find_google_user(cursor, google_id)
        if user_id is None:
            raise
    return user_id


def _find_google_user(cursor, google_id: str) -> str | None:
    cursor.execute(
        "SELECT u.id, u.is_banned FROM oauth_accounts AS o "
        "JOIN users AS u ON u.id = o.user_id "
        "WHERE o.provider = %s AND o.provider_user_id = %s",
        ("google", google_id),
    )
    user = cursor.fetchone()
    if user is None:
        return None
    user_id, is_banned = user
    if is_banned:
        raise HTTPException(status_code=403, detail="Twoje konto zostało zbanowane")
    return user_id
