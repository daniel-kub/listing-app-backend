from uuid import uuid4

from fastapi import BackgroundTasks, HTTPException, status  # type: ignore
from mysql.connector.errors import IntegrityError  # type: ignore
from pydantic import BaseModel, EmailStr  # type: ignore

import db
from auth.otp import OTP_TTL_MINUTES, PURPOSE_REGISTER, store_otp
from auth.passwords import NewPassword, hash_password
from message.email import register_email


class RegisterData(BaseModel):
    email: EmailStr
    password: NewPassword


class EmailData(BaseModel):
    email: str


class VerifyEmailData(BaseModel):
    email: str
    code: str


def register(email: str, password: str, background_task: BackgroundTasks):
    user_id = str(uuid4())
    password_hash = hash_password(password)

    try:
        with db.cursor(transaction=True, dictionary=True) as cursor:
            cursor.execute(
                "INSERT INTO users (id, email, password_hash) VALUES (%s, %s, %s)",
                (user_id, email, password_hash),
            )
            otp_code = store_otp(cursor, user_id, PURPOSE_REGISTER)
    except IntegrityError as exc:
        if exc.errno != 1062:
            raise
        with db.cursor() as cursor:
            cursor.execute("SELECT email_verified_at FROM users WHERE email = %s", (email,))
            info = cursor.fetchone()
        if info is None:
            raise
        if info[0] is not None:
            detail = "Konto już zarejestrowane i zweryfikowane"
        else:
            detail = ("Konto już zarejestrowane, lecz nie przeszło weryfikacji. "
                      "Poproś o nowy kod albo zresetuj hasło.")
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail) from exc

    if otp_code is not None:
        background_task.add_task(register_email, email, otp_code, OTP_TTL_MINUTES)
    return {"register": "Zarejestrowano poprawnie, czekaj na email"}
