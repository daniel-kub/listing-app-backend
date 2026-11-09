from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import secrets
from uuid import uuid4
from fastapi import BackgroundTasks, HTTPException, status  
import db
import os
from message.email import reset_password_email, register_email
import bcrypt
from pydantic import BaseModel

class PasswordChange(BaseModel):
    email: str
    code: str
    new_password: str

OTP_SECRET = os.environ["OTP_SECRET"].encode("utf-8")


def hash_otp(user_id: str, purpose: str, code: str) -> str:
    message = f"{user_id}:{purpose}:{code}".encode("utf-8")
    return hmac.new(OTP_SECRET, message, hashlib.sha256).hexdigest()


def _lock_user(cursor, email: str):
    cursor.execute(
        "SELECT id FROM listing_app.users WHERE email = %s FOR UPDATE",
        (email,),
    )
    return cursor.fetchone()


def _latest_otp(cursor, email: str, purpose: str):
    user = _lock_user(cursor, email)
    if user is None:
        return None

    cursor.execute(
        """
        SELECT id AS otp_id, user_id, code_hash, attempts, used_at,
               expires_at <= UTC_TIMESTAMP(3) AS expired
        FROM listing_app.otp_codes
        WHERE user_id = %s AND purpose = %s
        ORDER BY created_at DESC, id DESC
        LIMIT 1 FOR UPDATE
        """,
        (user["id"], purpose),
    )
    return cursor.fetchone()


def store_otp(cursor, user_id: str, purpose: str) -> str:
    otp_code = f"{secrets.randbelow(1_000_000):06d}"
    code_hash = hash_otp(user_id, purpose, otp_code)
    expires_at = (
        datetime.now(timezone.utc) + timedelta(minutes=10)
    ).replace(tzinfo=None)

    cursor.execute(
        "DELETE FROM listing_app.otp_codes WHERE user_id = %s AND purpose = %s",
        (user_id, purpose),
    )
    cursor.execute(
        """
        INSERT INTO listing_app.otp_codes
            (id, user_id, purpose, code_hash, expires_at)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (str(uuid4()), user_id, purpose, code_hash, expires_at),
    )
    return otp_code


def send_otp(email: str, purpose: str, background_task: BackgroundTasks):
    with db.cursor(transaction=True, dictionary=True) as cursor:
        user = _lock_user(cursor, email)
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Nie znaleziono użytkownika",
            )
        otp_code = store_otp(cursor, user["id"], purpose)

    if purpose == "reset_password":
        background_task.add_task(reset_password_email, email, otp_code)
    elif purpose == "register":
        background_task.add_task(register_email, email, otp_code)

    return {"message": "Nowy kod został zlecony do wysłania"}


def verify_email_otp(email: str, code: str):
    purpose = "register"
    accepted = False

    with db.cursor(transaction=True, dictionary=True) as cursor:
        otp = _latest_otp(cursor, email, purpose)

        if (
            otp is not None
            and otp["used_at"] is None
            and not otp["expired"]
            and otp["attempts"] < 5
        ):
            provided_hash = hash_otp(
                otp["user_id"],
                purpose,
                code,
            )

            if hmac.compare_digest(
                provided_hash,
                otp["code_hash"],
            ):
                cursor.execute(
                    """
                    UPDATE listing_app.otp_codes
                    SET used_at = UTC_TIMESTAMP(3)
                    WHERE id = %s
                    """,
                    (otp["otp_id"],),
                )

                cursor.execute(
                    """
                    UPDATE listing_app.users
                    SET email_verified_at = UTC_TIMESTAMP(3)
                    WHERE id = %s
                    """,
                    (otp["user_id"],),
                )

                accepted = True

            else:
                cursor.execute(
                    """
                    UPDATE listing_app.otp_codes
                    SET attempts = attempts + 1
                    WHERE id = %s
                    """,
                    (otp["otp_id"],),
                )

    if not accepted:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Kod nieprawidłowy, wygasł lub został wykorzystany",
        )

    return {"message": "Adres e-mail potwierdzony poprawnie"}


def verify_change_password_otp(email: str, code: str, password: str):
    purpose = "reset_password"
    accepted = False

    with db.cursor(transaction=True, dictionary=True) as cursor:
        otp = _latest_otp(cursor, email, purpose)

        if (
            otp is not None
            and otp["used_at"] is None
            and not otp["expired"]
            and otp["attempts"] < 5
        ):
            provided_hash = hash_otp(
                otp["user_id"],
                purpose,
                code,
            )

            if hmac.compare_digest(
                provided_hash,
                otp["code_hash"],
            ):
                password_hash = bcrypt.hashpw(
                    password.encode("utf-8"),
                    bcrypt.gensalt(),
                ).decode("utf-8")
                cursor.execute(
                    """
                    UPDATE listing_app.otp_codes
                    SET used_at = UTC_TIMESTAMP(3)
                    WHERE id = %s
                    """,
                    (otp["otp_id"],),
                )
                cursor.execute(
                    """
                    UPDATE listing_app.users
                    SET password_hash = %s
                    WHERE id = %s
                    """,
                    (password_hash, otp["user_id"]),
                )

                accepted = True

            else:
                cursor.execute(
                    """
                    UPDATE listing_app.otp_codes
                    SET attempts = attempts + 1
                    WHERE id = %s
                    """,
                    (otp["otp_id"],),
                )

    if not accepted:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Kod nieprawidłowy, wygasł lub został wykorzystany",
        )

    return {"message": "Kod do zmiany hasła potwierdzony poprawnie"}
