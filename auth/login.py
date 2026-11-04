import bcrypt  # pyright: ignore[reportMissingImports]
from fastapi import HTTPException, status  # type: ignore
from pydantic import BaseModel  # pyright: ignore[reportMissingImports]

import db
from auth.session import create_session


class LoginData(BaseModel):
    login: str
    password: str
    device_name: str | None = None
    device_type: str | None = None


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

    mycursor.close()
    return create_session(
        user_id, user_agent, ip,
        device_name=data.device_name,
        device_type=data.device_type,
    )
