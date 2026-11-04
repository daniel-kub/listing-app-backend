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
from auth.otp import send_otp, hash_otp

class RegisterData(BaseModel):
    login: str
    password: str

class VerifyEmailData(BaseModel):
    email: str
    code: str

OTP_SECRET = os.environ["OTP_SECRET"].encode("utf-8")





def register(login: str,password: str,background_task: BackgroundTasks,):
    user_id = str(uuid4())
    purpose = "register"

    password_hash = bcrypt.hashpw(
        password.encode("utf-8"),
        bcrypt.gensalt(),
    ).decode("utf-8")

    mycursor = db.connection.cursor()
    try:
        mycursor.execute("INSERT INTO listing_app.users (id, email, password_hash)VALUES (%s, %s, %s)",(user_id, login, password_hash))
        send_otp(login, purpose, background_task)
        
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
    return {
        "register": "Zarejestrowano poprawnie, czekaj na email"
    }
