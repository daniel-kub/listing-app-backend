"""Konfiguracja aplikacji wczytywana z .env.

Każdy moduł bierze ustawienia stąd, więc kolejność importów nie ma znaczenia.
"""
import json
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

# Z kluczem Resend maile idą przez jego API (HTTPS), bo Railway blokuje SMTP; bez klucza przez SMTP.
RESEND_API_KEY = os.environ.get("RESEND_API_KEY") or None
if RESEND_API_KEY:
    # Adres w domenie zweryfikowanej na https://resend.com/domains
    EMAIL_FROM = _required("EMAIL_FROM")
    EMAIL_SMTP = EMAIL_NAME = EMAIL_PASSWORD = EMAIL_PORT = None
else:
    EMAIL_SMTP = _required("EMAIL_SMTP")
    EMAIL_NAME = _required("EMAIL_NAME")
    EMAIL_PASSWORD = _required("EMAIL_PASSWORD")
    EMAIL_PORT = int(_required("EMAIL_PORT"))
    EMAIL_FROM = EMAIL_NAME
EMAIL_WITH_AUTO_VERIFY = _required("EMAIL_WITH_AUTO_VERIFY")
OAUTH_PROVIDER = _required("OAUTH_PROVIDER")

def _secret(name: str, min_length: int = 32) -> str:
    value = _required(name)
    if len(value) < min_length:
        raise RuntimeError(
            f"{name} jest za krótki (min. {min_length} znaków). Wygeneruj nowy: "
            'python3 -c "import secrets; print(secrets.token_urlsafe(48))"'
        )
    return value


OTP_SECRET = _secret("OTP_SECRET").encode("utf-8")
JWT_SECRET = _secret("JWT_SECRET")
GOOGLE_CLIENT_IDS = [v.strip() for v in _required("GOOGLE_CLIENT_IDS").split(",") if v.strip()]

# GorkaAPI (https://gorkaapi.pl/dev/apps). Sekret tylko w .env, nigdy w aplikacji mobilnej.
GORKA_CLIENT_ID = _required("GORKA_CLIENT_ID")
GORKA_CLIENT_SECRET = _required("GORKA_CLIENT_SECRET")
# Callback backendu, co do znaku taki jak w panelu GorkaAPI.
GORKA_REDIRECT_URI = _required("GORKA_REDIRECT_URI")
# Dozwolone deep linki aplikacji (dokładne dopasowanie), np. listingapp://auth
GORKA_APP_REDIRECTS = [v.strip() for v in _required("GORKA_APP_REDIRECTS").split(",") if v.strip()]

# Katalog na przesłane pliki (zdjęcia ogłoszeń w podkatalogu listings/).
UPLOAD_DIR = _required("UPLOAD_DIR")

def _bool(name: str) -> bool:
    value = _required(name).strip().lower()
    if value not in ("true", "false"):
        raise RuntimeError(f"{name} musi mieć wartość true albo false")
    return value == "true"


# true = nowe ogłoszenia czekają na weryfikację przez JEV (verification/cron.py),
# false = są od razu zaakceptowane.
AI_VERIFICATION_MODE = _bool("AI_VERIFICATION_MODE")
# Klucz Claude API dla verification/jev.py; potrzebny tylko przy włączonej weryfikacji.
ANTHROPIC_API_KEY = _required("ANTHROPIC_API_KEY") if AI_VERIFICATION_MODE else None


def _service_account(name: str) -> dict | None:
    value = os.environ.get(name)
    if not value:
        return None
    try:
        account = json.loads(value)
        valid = all(account[key] for key in ("project_id", "client_email", "private_key", "token_uri"))
    except (ValueError, KeyError, TypeError):
        valid = False
    if not valid:
        # Bez wartości w komunikacie: to klucz prywatny.
        raise RuntimeError(f"{name} musi zawierać cały plik JSON klucza konta usługi Firebase")
    return account


# Opcjonalne: klucz konta usługi Firebase (treść pliku JSON). Puste = bez powiadomień push.
FCM_SERVICE_ACCOUNT = _service_account("FCM_SERVICE_ACCOUNT")
