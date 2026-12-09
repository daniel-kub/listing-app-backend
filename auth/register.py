from uuid import uuid4
import db

from pydantic import BaseModel # type: ignore
import bcrypt # type: ignore
from fastapi import BackgroundTasks, HTTPException, status # type: ignore
from mysql.connector.errors import IntegrityError # type: ignore
from message.email import register_email
from auth.otp import store_otp

class RegisterData(BaseModel):
    email: str
    password: str

class VerifyEmailData(BaseModel):
    email: str
    code: str

def register(email: str,password: str,background_task: BackgroundTasks,):
    user_id = str(uuid4())

    password_hash = bcrypt.hashpw(
        password.encode("utf-8"),
        bcrypt.gensalt(),
    ).decode("utf-8")

    try:
        with db.cursor(transaction=True) as cursor:
            cursor.execute(
                "INSERT INTO listing_app.users (id, email, password_hash) VALUES (%s, %s, %s)",
                (user_id, email, password_hash),
            )
            otp_code = store_otp(cursor, user_id, "register")
    except IntegrityError as exc:
        if exc.errno != 1062:
            raise
        with db.cursor() as cursor:
            cursor.execute(
                "SELECT email_verified_at FROM listing_app.users WHERE email = %s",
                (email,),
            )
            info = cursor.fetchone()
        if info is None:
            raise
        if info[0] is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Konto już zarejestrowane i zweryfikowane",
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Konto już zarejestrowane, lecz nie przeszło weryfikacji.",
        ) from exc

    background_task.add_task(register_email, email, otp_code)
    return {
        "register": "Zarejestrowano poprawnie, czekaj na email"
    }
