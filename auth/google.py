
import os
from datetime import datetime, timedelta, timezone

import jwt # pyright: ignore[reportMissingImports]
from fastapi import FastAPI, HTTPException # pyright: ignore[reportMissingImports]
from pydantic import BaseModel # type: ignore
from google.oauth2 import id_token # type: ignore
from google.auth.transport import requests # type: ignore

app = FastAPI()

GOOGLE_CLIENT_IDS = [
    value.strip()
    for value in os.environ["GOOGLE_CLIENT_IDS"].split(",")
]

JWT_SECRET = os.environ["JWT_SECRET"]


class GoogleLoginRequest(BaseModel):
    id_token: str



def google_login(data: GoogleLoginRequest, request_user_agent: str | None, request_ip: str | None):
    try:
        google_user = id_token.verify_oauth2_token(
            data.id_token,
            requests.Request(),
        )

        if google_user.get("aud") not in GOOGLE_CLIENT_IDS:
            raise ValueError("Invalid audience")

        if google_user.get("iss") not in (
            "accounts.google.com",
            "https://accounts.google.com",
        ):
            raise ValueError("Invalid issuer")

        if google_user.get("email_verified") is not True:
            raise ValueError("Email not verified")

    except ValueError:
        raise HTTPException(
            status_code=401,
            detail="Nieprawidłowy token Google"
        )

    google_id = google_user["sub"]
    email = google_user["email"]
    name = google_user.get("name")

    # TODO:
    # 1. Znajdź konto przez provider="google" i google_id.
    # 2. Jeśli nie istnieje, utwórz konto w PostgreSQL.
    # 3. Użyj wewnętrznego UUID użytkownika jako JWT sub.

    now = datetime.now(timezone.utc)

    access_token = jwt.encode(
        {
            "sub": google_id,  # Demo: zastąp UUID z bazy
            "type": "access",
            "iat": now,
            "exp": now + timedelta(minutes=15),
        },
        JWT_SECRET,
        algorithm="HS256",
    )

    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": {
            "email": email,
            "name": name,
        },
    }
