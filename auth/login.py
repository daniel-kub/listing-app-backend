import hashlib
import os
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import bcrypt  # pyright: ignore[reportMissingImports]
import jwt  # type: ignore
from fastapi import Depends, HTTPException, status  # type: ignore
from fastapi.security import HTTPBearer  # type: ignore
from pydantic import BaseModel  # pyright: ignore[reportMissingImports]

import db

JWT_SECRET = os.environ["JWT_SECRET"]
ACCESS_TTL = timedelta(minutes=15)
REFRESH_TTL = timedelta(days=30)


class LoginData(BaseModel):
    login: str
    password: str
    device_name: str | None = None
    device_type: str | None = None


class RefreshData(BaseModel):
    refresh_token: str


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _make_access_token(user_id: str, session_id: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "sid": session_id,
        "iat": now,
        "exp": now + ACCESS_TTL,
    }
    return jwt.encode(payload, JWT_SECRET, algorithm="HS256")


def login(data: LoginData, user_agent: str | None, ip: str | None):
    mycursor = db.connection.cursor()
    query = "SELECT id, password_hash, email_verified_at, is_active FROM users WHERE email = %s"
    mycursor.execute(query, (data.login,))
    myresult = mycursor.fetchone()

    if myresult is None:
        mycursor.close()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Niepoprawny login lub hasło",
            headers={"WWW-Authenticate": "Bearer"})

    user_id, password_hash, verified_at, is_active = myresult

    if verified_at is None:
        mycursor.close()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Wymagana weryfikacja emaila")
    if is_active == 0:
        mycursor.close()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Twoje konto zostało zbanowane")
    if not password_hash:
        mycursor.close()
        raise HTTPException(status_code=status.HTTP_405_METHOD_NOT_ALLOWED,
            detail="Konto wymaga logowania poprzez platforme",
            headers={"WWW-Authenticate": "Bearer"})

    if not bcrypt.checkpw(data.password.encode("utf-8"), password_hash.encode("utf-8")):
        mycursor.close()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Niepoprawny login lub hasło")

    # hasło OK -> tworzymy sesję dla tego urządzenia
    session_id = str(uuid.uuid4())
    refresh_token = secrets.token_urlsafe(48)
    now = datetime.now(timezone.utc).replace(tzinfo=None)  # DATETIME(3) w UTC

    mycursor.execute(
        """INSERT INTO sessions
           (id, user_id, token_hash, device_type, device_name, user_agent, ip_address,
            created_at, last_used_at, expires_at)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (session_id, user_id, _hash_token(refresh_token),
         data.device_type, data.device_name, user_agent, ip,
         now, now, now + REFRESH_TTL),
    )
    db.connection.commit()
    mycursor.close()

    return {
        "access_token": _make_access_token(user_id, session_id),
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "expires_in": int(ACCESS_TTL.total_seconds()),
    }


def refresh(refresh_token: str):
    token_hash = _hash_token(refresh_token)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    mycursor = db.connection.cursor()
    mycursor.execute(
        "SELECT id, user_id FROM sessions "
        "WHERE token_hash = %s AND revoked_at IS NULL AND expires_at > %s",
        (token_hash, now),
    )
    row = mycursor.fetchone()
    if row is None:
        mycursor.close()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sesja wygasła")

    session_id, user_id = row
    new_refresh = secrets.token_urlsafe(48) 
    mycursor.execute(
        "UPDATE sessions SET prev_token_hash = token_hash, token_hash = %s, "
        "rotated_at = %s, last_used_at = %s, expires_at = %s WHERE id = %s",
        (_hash_token(new_refresh), now, now, now + REFRESH_TTL, session_id),
    )
    db.connection.commit()
    mycursor.close()

    return {
        "access_token": _make_access_token(user_id, session_id),
        "refresh_token": new_refresh,
        "token_type": "bearer",
        "expires_in": int(ACCESS_TTL.total_seconds()),
    }


bearer = HTTPBearer()

def get_current_user(creds=Depends(bearer)):
    """Sesja na czas działania aplikacji: sprawdza tylko podpis JWT, bez bazy."""
    try:
        payload = jwt.decode(creds.credentials, JWT_SECRET, algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token wygasł")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Nieprawidłowy token")
    return {"user_id": payload["sub"], "session_id": payload["sid"]}