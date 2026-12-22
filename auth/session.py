import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import jwt  # type: ignore  # PyJWT
from fastapi import Depends, HTTPException, status  # type: ignore
from fastapi.security import HTTPBearer  # type: ignore

import config
import db

ACCESS_TTL = timedelta(minutes=15)
REFRESH_TTL = timedelta(days=30)
# Okno, w którym ponowne użycie poprzedniego refresh tokenu traktujemy jako
# wyścig klienta (np. dwa równoległe odświeżenia), a nie kradzież.
REUSE_GRACE = timedelta(seconds=30)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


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
    return jwt.encode(payload, config.JWT_SECRET, algorithm="HS256")


def _session_tokens(user_id: str, session_id: str, refresh_token: str):
    return {
        "access_token": _make_access_token(user_id, session_id),
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "expires_in": int(ACCESS_TTL.total_seconds()),
    }


def _expired():
    return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sesja wygasła")


def create_session(
    user_id: str,
    user_agent: str | None,
    ip: str | None,
    device_name: str | None = None,
    device_type: str | None = None,
):
    session_id = str(uuid.uuid4())
    refresh_token = secrets.token_urlsafe(48)
    now = _utcnow()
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


def refresh(refresh_token: str):
    token_hash = _hash_token(refresh_token)
    now = _utcnow()
    new_refresh = secrets.token_urlsafe(48)

    with db.cursor(transaction=True) as cursor:
        cursor.execute(
            "SELECT s.id, s.user_id FROM sessions AS s JOIN users AS u ON u.id = s.user_id "
            "WHERE s.token_hash = %s AND s.revoked_at IS NULL AND s.expires_at > %s "
            "AND u.is_active = 1 AND u.is_banned = 0 FOR UPDATE",
            (token_hash, now),
        )
        row = cursor.fetchone()

        if row is None:
            _handle_reused_token(cursor, token_hash, now)
        else:
            session_id, user_id = row
            cursor.execute(
                "UPDATE sessions SET prev_token_hash = token_hash, token_hash = %s, "
                "rotated_at = %s, last_used_at = %s, expires_at = %s WHERE id = %s",
                (_hash_token(new_refresh), now, now, now + REFRESH_TTL, session_id),
            )

    # Wyjątek dopiero po zatwierdzeniu transakcji, żeby unieważnienie sesji
    # przy wykrytej kradzieży nie zostało wycofane.
    if row is None:
        raise _expired()
    return _session_tokens(user_id, session_id, new_refresh)


def _handle_reused_token(cursor, token_hash: str, now: datetime):
    """Ktoś użył poprzedniego (już zrotowanego) refresh tokenu.

    Poza krótkim oknem tolerancji oznacza to, że token wyciekł:
    unieważniamy całą sesję, żeby wylogować również złodzieja.
    """
    cursor.execute(
        "SELECT id, rotated_at FROM sessions "
        "WHERE prev_token_hash = %s AND revoked_at IS NULL FOR UPDATE",
        (token_hash,),
    )
    row = cursor.fetchone()
    if row is None:
        return
    session_id, rotated_at = row
    if rotated_at is not None and now - rotated_at <= REUSE_GRACE:
        return
    cursor.execute("UPDATE sessions SET revoked_at = %s WHERE id = %s", (now, session_id))


def revoke_session(user_id: str, session_id: str) -> bool:
    with db.cursor() as cursor:
        cursor.execute(
            "UPDATE sessions SET revoked_at = UTC_TIMESTAMP(3) "
            "WHERE id = %s AND user_id = %s AND revoked_at IS NULL",
            (session_id, user_id),
        )
        return cursor.rowcount == 1


def revoke_all_sessions(cursor, user_id: str, except_session_id: str | None = None):
    # `<=>` (NULL-safe): bez wyjątku (NULL) wylogowuje wszystkie sesje.
    cursor.execute(
        "UPDATE sessions SET revoked_at = UTC_TIMESTAMP(3) "
        "WHERE user_id = %s AND revoked_at IS NULL AND NOT (id <=> %s)",
        (user_id, except_session_id),
    )


bearer = HTTPBearer()


# Stany konta (users.state), które mają dostęp do aplikacji.
ALLOWED_STATES = ("verified", "admin")

# `code` jest stałe i przeznaczone dla frontendu, `message` dla użytkownika.
_STATE_ERRORS = {
    "uncreated_account": {
        "code": "ACCOUNT_NOT_CREATED",
        "message": "Konto nie zostało jeszcze założone. Uzupełnij profil.",
    },
    "unverified": {
        "code": "ACCOUNT_NOT_VERIFIED",
        "message": "Konto nie zostało jeszcze zweryfikowane.",
    },
}


def _authenticate(creds) -> tuple[dict, str]:
    """Weryfikuje JWT oraz to, czy sesja jest aktywna, a konto niezbanowane.

    Dzięki sprawdzeniu w bazie wylogowanie i ban działają od razu,
    a nie dopiero po wygaśnięciu access tokenu. Zwraca (użytkownik, stan konta).
    """
    try:
        payload = jwt.decode(creds.credentials, config.JWT_SECRET, algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token wygasł")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Nieprawidłowy token")

    with db.cursor() as cursor:
        cursor.execute(
            "SELECT u.state FROM sessions AS s JOIN users AS u ON u.id = s.user_id "
            "WHERE s.id = %s AND s.user_id = %s AND s.revoked_at IS NULL "
            "AND s.expires_at > UTC_TIMESTAMP(3) AND u.is_active = 1 AND u.is_banned = 0",
            (payload["sid"], payload["sub"]),
        )
        row = cursor.fetchone()
    if row is None:
        raise _expired()

    return {"user_id": payload["sub"], "session_id": payload["sid"]}, row[0]


def get_current_session(creds=Depends(bearer)):
    """Zalogowany użytkownik w dowolnym stanie konta (np. do wylogowania)."""
    user, _state = _authenticate(creds)
    return user


def get_current_user(creds=Depends(bearer)):
    """Zalogowany użytkownik z kontem w stanie verified albo admin.

    W pozostałych stanach 403 z {"detail": {"code": ..., "message": ...}}.
    """
    user, state = _authenticate(creds)
    if state not in ALLOWED_STATES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=_STATE_ERRORS.get(state, _STATE_ERRORS["unverified"]),
        )
    return user


def not_admin():
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={"code": "NOT_ADMIN", "message": "To konto nie ma uprawnień administratora."},
    )


def get_current_admin(creds=Depends(bearer)):
    """Zalogowany administrator. Stan jest czytany z bazy, więc odebranie roli działa od razu."""
    user, state = _authenticate(creds)
    if state != "admin":
        raise not_admin()
    return user
