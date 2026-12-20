import hashlib
import hmac
import secrets
from uuid import uuid4

from fastapi import BackgroundTasks, HTTPException, status  # type: ignore
from pydantic import BaseModel  # type: ignore

import config
import db
from auth.passwords import NewPassword, hash_password
from auth.session import revoke_all_sessions
from message.email import register_email, reset_password_email

PURPOSE_REGISTER = "register"
PURPOSE_RESET_PASSWORD = "reset_password"

OTP_TTL_MINUTES = 10
MAX_ATTEMPTS = 5
# Limity wysyłki: bez nich dałoby się zgadywać kod w nieskończoność,
# prosząc za każdym razem o nowy (a przy okazji zasypać kogoś mailami).
RESEND_COOLDOWN_SECONDS = 60
MAX_CODES_PER_HOUR = 5

_GENERIC_SENT = {"message": "Jeśli konto istnieje, wysłaliśmy nowy kod"}
_INVALID_CODE = "Kod nieprawidłowy, wygasł lub został wykorzystany"


class PasswordChange(BaseModel):
    email: str
    code: str
    new_password: NewPassword


def hash_otp(user_id: str, purpose: str, code: str) -> str:
    message = f"{user_id}:{purpose}:{code}".encode("utf-8")
    return hmac.new(config.OTP_SECRET, message, hashlib.sha256).hexdigest()


def _lock_user(cursor, email: str):
    """Wymaga kursora z dictionary=True."""
    cursor.execute(
        "SELECT id, email_verified_at, is_banned FROM users WHERE email = %s FOR UPDATE",
        (email,),
    )
    return cursor.fetchone()


def store_otp(cursor, user_id: str, purpose: str) -> str | None:
    """Tworzy nowy kod i unieważnia poprzednie.

    Wymaga kursora z dictionary=True. Zwraca None, gdy przekroczono limit wysyłki.
    """
    cursor.execute(
        """
        SELECT COUNT(*) AS sent_last_hour,
               COALESCE(MAX(created_at) > UTC_TIMESTAMP(3) - INTERVAL %s SECOND, 0) AS too_soon
        FROM otp_codes
        WHERE user_id = %s AND purpose = %s
          AND created_at > UTC_TIMESTAMP(3) - INTERVAL 1 HOUR
        """,
        (RESEND_COOLDOWN_SECONDS, user_id, purpose),
    )
    limits = cursor.fetchone()
    if limits["too_soon"] or limits["sent_last_hour"] >= MAX_CODES_PER_HOUR:
        return None

    # Stare wpisy zostają do liczenia limitu; sprzątamy dopiero te sprzed doby.
    cursor.execute(
        "DELETE FROM otp_codes WHERE user_id = %s AND purpose = %s "
        "AND created_at < UTC_TIMESTAMP(3) - INTERVAL 1 DAY",
        (user_id, purpose),
    )
    cursor.execute(
        "UPDATE otp_codes SET used_at = UTC_TIMESTAMP(3) "
        "WHERE user_id = %s AND purpose = %s AND used_at IS NULL",
        (user_id, purpose),
    )

    otp_code = f"{secrets.randbelow(1_000_000):06d}"
    cursor.execute(
        """
        INSERT INTO otp_codes (id, user_id, purpose, code_hash, created_at, expires_at)
        VALUES (%s, %s, %s, %s, UTC_TIMESTAMP(3), UTC_TIMESTAMP(3) + INTERVAL %s MINUTE)
        """,
        (str(uuid4()), user_id, purpose, hash_otp(user_id, purpose, otp_code), OTP_TTL_MINUTES),
    )
    return otp_code


def send_otp(email: str, purpose: str, background_task: BackgroundTasks):
    """Zawsze zwraca tę samą odpowiedź, żeby nie zdradzać, czy konto istnieje."""
    otp_code = None
    with db.cursor(transaction=True, dictionary=True) as cursor:
        user = _lock_user(cursor, email)
        if user is not None and not user["is_banned"]:
            already_verified = user["email_verified_at"] is not None
            if not (purpose == PURPOSE_REGISTER and already_verified):
                otp_code = store_otp(cursor, user["id"], purpose)

    if otp_code is not None:
        if purpose == PURPOSE_RESET_PASSWORD:
            background_task.add_task(reset_password_email, email, otp_code, OTP_TTL_MINUTES)
        elif purpose == PURPOSE_REGISTER:
            background_task.add_task(register_email, email, otp_code, OTP_TTL_MINUTES)

    return _GENERIC_SENT


def _consume_otp(cursor, email: str, purpose: str, code: str) -> str | None:
    """Sprawdza i zużywa kod. Zwraca user_id albo None.

    Błędna próba zwiększa licznik, więc transakcja musi zostać zatwierdzona
    również wtedy, gdy kod jest zły (wyjątek rzucamy dopiero po niej).
    """
    user = _lock_user(cursor, email)
    if user is None:
        return None

    cursor.execute(
        """
        SELECT id, code_hash, attempts, used_at,
               expires_at <= UTC_TIMESTAMP(3) AS expired
        FROM otp_codes
        WHERE user_id = %s AND purpose = %s
        ORDER BY created_at DESC, id DESC
        LIMIT 1 FOR UPDATE
        """,
        (user["id"], purpose),
    )
    otp = cursor.fetchone()
    if otp is None or otp["used_at"] is not None or otp["expired"] or otp["attempts"] >= MAX_ATTEMPTS:
        return None

    if not hmac.compare_digest(hash_otp(user["id"], purpose, code), otp["code_hash"]):
        cursor.execute("UPDATE otp_codes SET attempts = attempts + 1 WHERE id = %s", (otp["id"],))
        return None

    cursor.execute("UPDATE otp_codes SET used_at = UTC_TIMESTAMP(3) WHERE id = %s", (otp["id"],))
    return user["id"]


def verify_email_otp(email: str, code: str):
    with db.cursor(transaction=True, dictionary=True) as cursor:
        user_id = _consume_otp(cursor, email, PURPOSE_REGISTER, code)
        if user_id is not None:
            cursor.execute(
                "UPDATE users SET is_active = 1, "
                "email_verified_at = COALESCE(email_verified_at, UTC_TIMESTAMP(3)) WHERE id = %s",
                (user_id,),
            )

    if user_id is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=_INVALID_CODE)
    return {"message": "Adres e-mail potwierdzony poprawnie"}


def verify_change_password_otp(email: str, code: str, new_password: str):
    # bcrypt jest wolny, więc liczymy go przed transakcją, żeby nie trzymać blokad.
    password_hash = hash_password(new_password)

    with db.cursor(transaction=True, dictionary=True) as cursor:
        user_id = _consume_otp(cursor, email, PURPOSE_RESET_PASSWORD, code)
        if user_id is not None:
            # Kod z maila potwierdza też własność adresu.
            cursor.execute(
                "UPDATE users SET password_hash = %s, is_active = 1, "
                "email_verified_at = COALESCE(email_verified_at, UTC_TIMESTAMP(3)) WHERE id = %s",
                (password_hash, user_id),
            )
            # Po zmianie hasła wylogowujemy wszystkie urządzenia (np. złodzieja).
            revoke_all_sessions(cursor, user_id)

    if user_id is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=_INVALID_CODE)
    return {"message": "Hasło zostało zmienione. Zaloguj się ponownie."}
