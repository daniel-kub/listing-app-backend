import uuid

from fastapi import BackgroundTasks, HTTPException, status  # type: ignore
from google.auth.transport import requests  # type: ignore
from google.oauth2 import id_token  # type: ignore
from mysql.connector.errors import IntegrityError  # type: ignore
from pydantic import BaseModel  # type: ignore

import config
import db
from auth.session import create_session, revoke_all_sessions
from message.email import account_linked_email

PROVIDER = "google"  # oauth_accounts.provider


class GoogleLoginRequest(BaseModel):
    id_token: str
    device_name: str | None = None
    device_type: str | None = None


class GoogleLinkRequest(BaseModel):
    id_token: str


def _verify_id_token(token: str) -> dict:
    """Dane z tokenu Google albo ValueError, gdy token nie jest dla naszej aplikacji."""
    google_user = id_token.verify_oauth2_token(token, requests.Request())

    if google_user.get("aud") not in config.GOOGLE_CLIENT_IDS:
        raise ValueError("Invalid audience")
    if google_user.get("iss") not in ("accounts.google.com", "https://accounts.google.com"):
        raise ValueError("Invalid issuer")
    if google_user.get("email_verified") is not True:
        raise ValueError("Email not verified")
    return google_user


def google_login(data: GoogleLoginRequest, request_user_agent: str | None, request_ip: str | None):
    try:
        google_user = _verify_id_token(data.id_token)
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
                    detail="Konto z tym adresem email już istnieje. Zaloguj się dotychczasową metodą "
                           "i podepnij konto Google w ustawieniach.",
                )

            cursor.execute(
                "INSERT INTO oauth_accounts (id, user_id, provider, provider_user_id, provider_email) "
                "VALUES (%s, %s, %s, %s, %s)",
                (str(uuid.uuid4()), user_id, PROVIDER, google_id, email),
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
        (PROVIDER, google_id),
    )
    user = cursor.fetchone()
    if user is None:
        return None
    user_id, is_banned = user
    if is_banned:
        raise HTTPException(status_code=403, detail="Twoje konto zostało zbanowane")
    return user_id


def _link_error(http_status: int, code: str, message: str):
    return HTTPException(status_code=http_status, detail={"code": code, "message": message})


def _already_used():
    return _link_error(
        status.HTTP_409_CONFLICT, "GOOGLE_ALREADY_USED", "To konto Google jest już przypisane do innego konta."
    )


def link_google(user_id: str, data: GoogleLinkRequest, background_task: BackgroundTasks) -> dict:
    """POST /google/link (Bearer): podpina konto Google do konta z Bearera.

    Tylko do tego konta: niczego nie szukamy po mailu, a mail Google może być inny.
    Nie zmienia `users.state`, bo Google nie potwierdza tożsamości ucznia.
    """
    try:
        google_user = _verify_id_token(data.id_token)
    except ValueError:
        # 400, nie 401: aplikacja traktuje 401 jako wygasłą sesję i próbowałaby ją odświeżyć.
        raise _link_error(status.HTTP_400_BAD_REQUEST, "INVALID_GOOGLE_TOKEN", "Nieprawidłowy token Google")
    google_id = google_user["sub"]

    try:
        with db.cursor(transaction=True) as cursor:
            # Blokada konta: dwa równoległe żądania nie podepną dwóch różnych kont Google.
            cursor.execute("SELECT email FROM users WHERE id = %s FOR UPDATE", (user_id,))
            (account_email,) = cursor.fetchone()

            cursor.execute(
                "SELECT user_id, provider_user_id FROM oauth_accounts "
                "WHERE provider = %s AND (provider_user_id = %s OR user_id = %s)",
                (PROVIDER, google_id, user_id),
            )
            links = cursor.fetchall()
            if any(linked_user != user_id for linked_user, _ in links):
                raise _already_used()
            if any(linked_id != google_id for _, linked_id in links):
                raise _link_error(
                    status.HTTP_409_CONFLICT,
                    "GOOGLE_OTHER_LINKED",
                    "Do tego konta jest już przypisane inne konto Google.",
                )
            if not links:
                cursor.execute(
                    "INSERT INTO oauth_accounts (id, user_id, provider, provider_user_id, provider_email) "
                    "VALUES (%s, %s, %s, %s, %s)",
                    (str(uuid.uuid4()), user_id, PROVIDER, google_id, google_user["email"]),
                )
    except IntegrityError as exc:
        if exc.errno != 1062:
            raise
        # Równolegle ktoś podpiął to samo konto Google.
        raise _already_used()

    if not links:
        background_task.add_task(
            account_linked_email, account_email, "Google", google_user["email"],
            "zresetuj hasło, a potem odepnij to konto w ustawieniach aplikacji.",
        )
    return {"message": "Konto Google zostało podpięte"}


def unlink_google(user_id: str, session_id: str) -> dict:
    """DELETE /google/link (Bearer): odpina Google i wylogowuje pozostałe urządzenia.

    GorkaAPI celowo nie da się odpiąć: jedno konto szkolne mogłoby wtedy zweryfikować wiele kont.
    """
    with db.cursor(transaction=True) as cursor:
        cursor.execute("SELECT password_hash IS NOT NULL FROM users WHERE id = %s FOR UPDATE", (user_id,))
        (has_password,) = cursor.fetchone()
        cursor.execute("SELECT provider FROM oauth_accounts WHERE user_id = %s", (user_id,))
        providers = {provider for (provider,) in cursor.fetchall()}

        if PROVIDER not in providers:
            raise _link_error(
                status.HTTP_404_NOT_FOUND, "GOOGLE_NOT_LINKED", "Do tego konta nie jest podpięte konto Google."
            )
        if not can_unlink_google(bool(has_password), providers):
            raise _link_error(
                status.HTTP_409_CONFLICT,
                "LAST_LOGIN_METHOD",
                "To jedyny sposób logowania na to konto. Najpierw ustaw hasło przez reset hasła.",
            )
        cursor.execute("DELETE FROM oauth_accounts WHERE user_id = %s AND provider = %s", (user_id, PROVIDER))
        # Ktoś mógł się zalogować odpinanym kontem, a sesje nie pamiętają metody logowania.
        revoke_all_sessions(cursor, user_id, except_session_id=session_id)
    return {"message": "Konto Google zostało odpięte. Pozostałe urządzenia zostały wylogowane."}


def can_unlink_google(has_password: bool, providers) -> bool:
    """Po odpięciu musi zostać inny sposób logowania: hasło albo inne konto zewnętrzne."""
    return PROVIDER in providers and (has_password or len(providers) > 1)
