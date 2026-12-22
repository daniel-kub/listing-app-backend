"""Zmiana hasła przez zalogowanego użytkownika, po potwierdzeniu starym hasłem."""
from fastapi import HTTPException, status  # type: ignore
from pydantic import BaseModel  # type: ignore

import db
from auth.passwords import NewPassword, hash_password, verify_password
from auth.rate_limit import SlidingWindowLimiter
from auth.session import revoke_all_sessions

# Skradziona sesja nie może służyć do zgadywania hasła.
_failure_limiter = SlidingWindowLimiter(limit=5, window_seconds=15 * 60)


class ChangePasswordData(BaseModel):
    old_password: str
    new_password: NewPassword


def _error(http_status: int, code: str, message: str, headers: dict | None = None):
    return HTTPException(status_code=http_status, detail={"code": code, "message": message}, headers=headers)


def _wrong_password(user_id: str):
    _failure_limiter.hit(user_id)
    # 400, nie 401: aplikacja traktuje 401 jako wygasły token i próbowałaby go odświeżyć.
    return _error(status.HTTP_400_BAD_REQUEST, "WRONG_PASSWORD", "Obecne hasło jest niepoprawne.")


def change_password(user_id: str, session_id: str, data: ChangePasswordData):
    retry_after = _failure_limiter.retry_after(user_id)
    if retry_after:
        raise _error(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "TOO_MANY_ATTEMPTS",
            "Zbyt wiele prób. Spróbuj ponownie później.",
            {"Retry-After": str(retry_after)},
        )

    with db.cursor() as cursor:
        cursor.execute("SELECT password_hash FROM users WHERE id = %s", (user_id,))
        row = cursor.fetchone()
    old_hash = row[0] if row else None

    if old_hash is None:
        raise _error(
            status.HTTP_409_CONFLICT,
            "PASSWORD_NOT_SET",
            "To konto nie ma hasła. Ustaw je przez reset hasła.",
        )
    if not verify_password(data.old_password, old_hash):
        raise _wrong_password(user_id)
    _failure_limiter.reset(user_id)
    if data.new_password == data.old_password:
        raise _error(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "SAME_PASSWORD", "Nowe hasło musi być inne niż obecne."
        )

    # bcrypt jest wolny, więc liczymy go przed transakcją, żeby nie trzymać blokad.
    new_hash = hash_password(data.new_password)
    with db.cursor(transaction=True) as cursor:
        # Warunek na stary hash: hasło mogło się w międzyczasie zmienić (np. reset).
        cursor.execute(
            "UPDATE users SET password_hash = %s WHERE id = %s AND password_hash = %s",
            (new_hash, user_id, old_hash),
        )
        changed = cursor.rowcount == 1
        if changed:
            revoke_all_sessions(cursor, user_id, except_session_id=session_id)
    if not changed:
        raise _wrong_password(user_id)

    return {"message": "Hasło zostało zmienione. Pozostałe urządzenia zostały wylogowane."}
