import hashlib
import os
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import jwt  # type: ignore
from fastapi import Depends, HTTPException, status  # type: ignore
from fastapi.security import HTTPBearer  # type: ignore
from pydantic import BaseModel  # type: ignore

import db

JWT_SECRET = os.environ["JWT_SECRET"]
ACCESS_TTL = timedelta(minutes=15)
REFRESH_TTL = timedelta(days=30)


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


def create_session(
    user_id: str,
    user_agent: str | None,
    ip: str | None,
    device_name: str | None = None,
    device_type: str | None = None,
):
    session_id = str(uuid.uuid4())
    refresh_token = secrets.token_urlsafe(48)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with db.cursor() as cursor:
        cursor.execute(
            """INSERT INTO sessions
               (id, user_id, token_hash, device_type, device_name, user_agent, ip_address,
                created_at, last_used_at, expires_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (session_id, user_id, _hash_token(refresh_token),
             device_type, device_name, user_agent, ip,
             now, now, now + REFRESH_TTL),
        )

    return _session_tokens(user_id, session_id, refresh_token)


def _session_tokens(user_id: str, session_id: str, refresh_token: str):
    return {
        "access_token": _make_access_token(user_id, session_id),
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "expires_in": int(ACCESS_TTL.total_seconds()),
    }


def refresh(refresh_token: str):
    token_hash = _hash_token(refresh_token)
    print(f"Refreshing session with token hash: {token_hash}")
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    print(f"Current time: {now.isoformat()}")
    with db.cursor() as cursor:
        cursor.execute(
            "SELECT id, user_id FROM sessions "
            "WHERE token_hash = %s AND revoked_at IS NULL AND expires_at > %s",
            (token_hash, now),
        )
        row = cursor.fetchone()
        if row is None:
            print("No session found")
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sesja wygasła")

        session_id, user_id = row
        new_refresh = secrets.token_urlsafe(48)
        cursor.execute(
            "UPDATE sessions SET prev_token_hash = token_hash, token_hash = %s, "
            "rotated_at = %s, last_used_at = %s, expires_at = %s "
            "WHERE id = %s AND token_hash = %s AND revoked_at IS NULL AND expires_at > %s",
            (_hash_token(new_refresh), now, now, now + REFRESH_TTL, session_id, token_hash, now),
        )
        
        if cursor.rowcount != 1:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sesja wygasła")

    return _session_tokens(user_id, session_id, new_refresh)


bearer = HTTPBearer()


def get_current_user(creds=Depends(bearer)):
    """Weryfikuje JWT oraz aktywność sesji w bazie."""
    try:
        payload = jwt.decode(
            creds.credentials,
            JWT_SECRET,
            algorithms=["HS256"]
        )

        print(f"Decoded JWT payload: {payload}")

        with db.cursor() as cursor:
            cursor.execute(
                """
                SELECT id
                FROM sessions
                WHERE id = %s
                  AND revoked_at IS NULL
                  AND expires_at > UTC_TIMESTAMP(3)
                """,
                (payload["sid"],)
            )

            row = cursor.fetchone()

        if row is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Sesja wygasła"
            )

    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token wygasł"
        )

    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Nieprawidłowy token"
        )

    return {
        "user_id": payload["sub"],
        "session_id": payload["sid"]
    }


def logout(session_id: str):
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with db.cursor() as cursor:
        cursor.execute(
            "UPDATE sessions SET revoked_at = %s WHERE id = %s AND revoked_at IS NULL",
            (now, session_id),
        )
def logout_device(session_id: str, user_id: str):
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with db.cursor() as cursor:
        cursor.execute(
            "UPDATE sessions SET revoked_at = %s WHERE id = %s AND user_id = %s AND revoked_at IS NULL",
            (now, session_id, user_id),
        )