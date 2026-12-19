from fastapi import HTTPException, status  # type: ignore
from pydantic import BaseModel  # type: ignore

import db
from auth.passwords import verify_password
from auth.session import create_session


class LoginData(BaseModel):
    email: str
    password: str
    device_name: str | None = None
    device_type: str | None = None


def login(data: LoginData, user_agent: str | None, ip: str | None):
    with db.cursor() as cursor:
        cursor.execute(
            "SELECT id, password_hash, email_verified_at, is_active FROM users WHERE email = %s",
            (data.email,),
        )
        row = cursor.fetchone()

    user_id, password_hash, verified_at, is_active = row if row else (None, None, None, None)

    # Hasło sprawdzamy przed czymkolwiek innym: bez poprawnego hasła odpowiedź
    # nie może zdradzać, czy konto istnieje, jest zbanowane albo działa przez Google.
    if not verify_password(data.password, password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Niepoprawny login lub hasło",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Twoje konto zostało zbanowane")
    if verified_at is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Wymagana weryfikacja emaila")

    return create_session(
        user_id, user_agent, ip,
        device_name=data.device_name,
        device_type=data.device_type,
    )
