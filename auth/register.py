import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone
from uuid import uuid4
import db

from pydantic import BaseModel # type: ignore
import bcrypt # type: ignore
from fastapi import BackgroundTasks, HTTPException, status # type: ignore
from mysql.connector.errors import IntegrityError # type: ignore
from message.email import register_email as mail

class RegisterData(BaseModel):
    login: str
    password: str

class VerifyEmailData(BaseModel):
    email: str
    code: str

OTP_SECRET = os.environ["OTP_SECRET"].encode("utf-8")


def hash_otp(user_id: str, purpose: str, code: str) -> str:
    message = f"{user_id}:{purpose}:{code}".encode("utf-8")
    return hmac.new(OTP_SECRET, message, hashlib.sha256).hexdigest()


def register(login: str,password: str,background_task: BackgroundTasks,):
    user_id = str(uuid4())
    purpose = "email_verify"
    otp_code = f"{secrets.randbelow(1_000_000):06d}"
    code_hash = hash_otp(user_id, purpose, otp_code)
    expires_at = (
        datetime.now(timezone.utc) + timedelta(minutes=10)
    ).replace(tzinfo=None)

    password_hash = bcrypt.hashpw(
        password.encode("utf-8"),
        bcrypt.gensalt(),
    ).decode("utf-8")

    mycursor = db.connection.cursor()
    try:
        mycursor.execute("INSERT INTO listing_app.users (id, email, password_hash)VALUES (%s, %s, %s)",(user_id, login, password_hash))
        mycursor.execute("INSERT INTO listing_app.otp_codes (id, user_id, purpose, code_hash, expires_at) VALUES (%s, %s, %s, %s, %s)",(str(uuid4()),user_id,purpose,code_hash,expires_at,))
        db.connection.commit()

    except IntegrityError as exc:
        db.connection.rollback()

        if exc.errno == 1062:
            mycursor.execute(
            """
            SELECT id, email_verified_at
            FROM listing_app.users
            WHERE email = %s
            """,
            (login,),
            )
            info = mycursor.fetchone()
            if(info[1] is not None):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Konto już zarejestrowane i zweryfikowane",
                )
            else:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Konto już zarejestrowane, lecz nie przeszło weryfikacji.",
                )

        raise

    except Exception:
        db.connection.rollback()
        raise

    finally:
        mycursor.close()

    background_task.add_task(mail,login, otp_code)

    return {
        "register": "Zarejestrowano poprawnie, czekaj na email"
    }
def verify_email_otp(email: str, code: str):
    purpose = "email_verify"
    accepted = False

    mycursor = db.connection.cursor(
        dictionary=True,
        buffered=True,
    )

    try:
        mycursor.execute("SELECT o.id AS otp_id, u.id AS user_id, o.code_hash, o.attempts, o.used_at, o.expires_at <= UTC_TIMESTAMP(3) AS expired FROM listing_app.otp_codes AS o JOIN listing_app.users AS u ON u.id = o.user_id WHERE u.email = %s AND o.purpose = %s ORDER BY o.created_at DESC, o.id DESC LIMIT 1 FOR UPDATE",(email, purpose),)

        otp = mycursor.fetchone()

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
                mycursor.execute(
                    """
                    UPDATE listing_app.otp_codes
                    SET used_at = UTC_TIMESTAMP(3)
                    WHERE id = %s
                    """,
                    (otp["otp_id"],),
                )

                mycursor.execute(
                    """
                    UPDATE listing_app.users
                    SET email_verified_at = UTC_TIMESTAMP(3)
                    WHERE id = %s
                    """,
                    (otp["user_id"],),
                )

                accepted = True

            else:
                mycursor.execute(
                    """
                    UPDATE listing_app.otp_codes
                    SET attempts = attempts + 1
                    WHERE id = %s
                    """,
                    (otp["otp_id"],),
                )

        db.connection.commit()

    except Exception:
        db.connection.rollback()
        raise

    finally:
        mycursor.close()

    if not accepted:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Kod nieprawidłowy, wygasł lub został wykorzystany",
        )

    return {"message": "Adres e-mail potwierdzony poprawnie"}
def resend_email_otp(
    email: str,
    background_task: BackgroundTasks,
):
    purpose = "email_verify"
    mycursor = db.connection.cursor(
        dictionary=True,
        buffered=True,
    )

    try:
        # Blokada użytkownika zapobiega równoczesnemu generowaniu
        # kilku kodów przez tę funkcję dla tego samego konta.
        mycursor.execute(
            """
            SELECT id
            FROM listing_app.users
            WHERE email = %s
            FOR UPDATE
            """,
            (email,),
        )

        user = mycursor.fetchone()

        if user is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Nie znaleziono użytkownika",
            )

        user_id = user["id"]

        otp_code = f"{secrets.randbelow(1_000_000):06d}"
        code_hash = hash_otp(user_id, purpose, otp_code)

        expires_at = (
            datetime.now(timezone.utc) + timedelta(minutes=10)
        ).replace(tzinfo=None)

        # Usuń wszystkie poprzednie kody potwierdzenia e-maila.
        mycursor.execute(
            """
            DELETE FROM listing_app.otp_codes
            WHERE user_id = %s AND purpose = %s
            """,
            (user_id, purpose),
        )

        mycursor.execute(
            """
            INSERT INTO listing_app.otp_codes
                (id, user_id, purpose, code_hash, expires_at)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (
                str(uuid4()),
                user_id,
                purpose,
                code_hash,
                expires_at,
            ),
        )

        db.connection.commit()

    except Exception:
        # Jeśli zapis nowego kodu się nie uda, usunięcie starego
        # również zostanie cofnięte.
        db.connection.rollback()
        raise

    finally:
        mycursor.close()

    background_task.add_task(mail, email, otp_code)

    return {"message": "Nowy kod został zlecony do wysłania"}