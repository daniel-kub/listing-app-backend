from fastapi import HTTPException, status  # type: ignore
from pydantic import BaseModel  # type: ignore

import db
from auth.passwords import verify_password
from auth.rate_limit import SlidingWindowLimiter
from auth.session import create_session, not_admin

# Wszystkie próby logowania z jednego IP (chroni przed masowym zgadywaniem haseł).
_ip_limiter = SlidingWindowLimiter(limit=30, window_seconds=60)
# Nieudane próby dla pary e-mail + IP. Klucz zawiera IP, żeby obcy nie mógł
# zablokować komuś konta samym wpisywaniem złych haseł.
_failure_limiter = SlidingWindowLimiter(limit=5, window_seconds=15 * 60)


class LoginData(BaseModel):
    email: str
    password: str
    device_name: str | None = None
    device_type: str | None = None


def _too_many(retry_after: int):
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail="Zbyt wiele prób logowania. Spróbuj ponownie później.",
        headers={"Retry-After": str(retry_after)},
    )


def login(data: LoginData, user_agent: str | None, ip: str | None, *, require_admin: bool = False):
    failure_key = f"{data.email.lower()}|{ip}"
    retry_after = max(_ip_limiter.retry_after(str(ip)), _failure_limiter.retry_after(failure_key))
    if retry_after:
        raise _too_many(retry_after)
    _ip_limiter.hit(str(ip))

    with db.cursor() as cursor:
        cursor.execute(
            "SELECT id, password_hash, is_active, is_banned, state FROM users WHERE email = %s",
            (data.email,),
        )
        row = cursor.fetchone()

    user_id, password_hash, is_active, is_banned, state = row if row else (None,) * 5

    # Hasło sprawdzamy przed czymkolwiek innym: bez poprawnego hasła odpowiedź
    # nie może zdradzać, czy konto istnieje, jest zbanowane albo działa przez Google.
    if not verify_password(data.password, password_hash):
        _failure_limiter.hit(failure_key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Niepoprawny login lub hasło",
            headers={"WWW-Authenticate": "Bearer"},
        )
    _failure_limiter.reset(failure_key)

    if is_banned:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Twoje konto zostało zbanowane")
    # is_active = 1 dopiero po potwierdzeniu adresu e-mail.
    if not is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Wymagana weryfikacja emaila")
    if require_admin and state != "admin":
        raise not_admin()

    return create_session(
        user_id, user_agent, ip,
        device_name=data.device_name,
        device_type=data.device_type,
    )
