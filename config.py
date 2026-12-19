"""Konfiguracja aplikacji wczytywana z .env.

Każdy moduł bierze ustawienia stąd, więc kolejność importów nie ma znaczenia.
"""
import os

from dotenv import load_dotenv  # type: ignore

load_dotenv()


def _required(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"Brak wymaganej zmiennej środowiskowej {name} (uzupełnij .env)")
    return value


DB_HOST = _required("DB_HOST")
DB_USER = _required("DB_USER")
DB_PASSWORD = _required("DB_PASSWORD")
DB_NAME = _required("DB_DB")

EMAIL_SMTP = _required("EMAIL_SMTP")
EMAIL_NAME = _required("EMAIL_NAME")
EMAIL_PASSWORD = _required("EMAIL_PASSWORD")
EMAIL_PORT = int(_required("EMAIL_PORT"))

OTP_SECRET = _required("OTP_SECRET").encode("utf-8")
JWT_SECRET = _required("JWT_SECRET")
GOOGLE_CLIENT_IDS = [v.strip() for v in _required("GOOGLE_CLIENT_IDS").split(",") if v.strip()]
