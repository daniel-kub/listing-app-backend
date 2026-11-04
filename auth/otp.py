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


def send_otp(email:str, purpose: str, background_task: BackgroundTasks):
    mycursor = db.connection.cursor(
        dictionary=True,
        buffered=True,
    )
    try:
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
            print(user)
    
            if user == None:
                print("Nie znaleziono użytkownika")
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
            db.connection.rollback()
            raise
    
    finally:
            mycursor.close()
    if purpose == "reset_password":
            background_task.add_task(reset_password_email, email, otp_code)
    elif purpose == "register":
            background_task.add_task(register_email, email, otp_code)

    
    return {"message": "Nowy kod został zlecony do wysłania"}
def verify_email_otp(email: str, code: str):
    purpose = "register"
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
def verify_change_password_otp(email: str, code: str, password: str):
    purpose = "reset_password"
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
                password_hash = bcrypt.hashpw(
                        password.encode("utf-8"),
                        bcrypt.gensalt(),
                    ).decode("utf-8")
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
                    SET password_hash = %s
                    WHERE email = %s
                    """,
                    (password_hash, email),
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

    return {"message": "Kod do zmiany hasła potwierdzony poprawnie"}