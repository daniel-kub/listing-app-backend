"""Logowanie przez GorkaAPI (szkolne OpenID Connect) dla aplikacji mobilnej.

Na podstawie reference/python.py ze skilla https://gorkaapi.pl/brand/gorkaapi/SKILL.md
(authorization code + PKCE S256, sekret tylko na serwerze), przeniesione na FastAPI
i dostosowane do React Native, które nie ma ciasteczek sesji przeglądarki:

1. Aplikacja losuje własny `code_verifier`, otwiera w przeglądarce systemowej
   GET /api/auth/gorkaapi/login?app_redirect=...&code_challenge=<S256 weryfikatora>.
2. Serwer zapisuje w bazie `state` i własny `code_verifier` (dla GorkaAPI)
   i przekierowuje na authorization_endpoint.
3. GorkaAPI wraca na GET /api/auth/gorkaapi/callback. Serwer sprawdza i zużywa
   `state`, wymienia kod na tokeny (Basic auth), pobiera /userinfo, zapisuje
   użytkownika po `sub` i przekierowuje na deep link aplikacji z jednorazowym
   kodem logowania (2 minuty).
4. Aplikacja wysyła POST /api/auth/gorkaapi/token z tym kodem i swoim
   `code_verifier` i dostaje nasze tokeny sesji (jak przy zwykłym logowaniu).
   Dzięki weryfikatorowi kodu nie wykorzysta inna aplikacja, która
   przechwyciłaby deep link.

Weryfikacja istniejącego konta (purpose = 'link'): zalogowany użytkownik (Bearer)
wysyła POST /api/auth/gorkaapi/verify i dostaje adres do otwarcia w przeglądarce.
Dalej jak wyżej, tylko callback niczego nie przypina: zapisuje `sub` z GorkaAPI,
a przypięcie do konta z Bearera robi dopiero POST /api/auth/gorkaapi/verify/complete
(Bearer + kod + weryfikator). Dzięki temu ktoś, kto wyśle ofierze swój link,
nie przypnie jej konta szkolnego do siebie: kod trafi na telefon ofiary.
Mail z GorkaAPI może się różnić od maila konta i niczego tu nie wyszukujemy po mailu.

Tokeny GorkaAPI nie są nigdzie zapisywane: profil bierzemy z /userinfo i je porzucamy.
"""
import base64
import hashlib
import hmac
import html
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from urllib.parse import quote, urlencode

import requests  # type: ignore
from fastapi import BackgroundTasks, HTTPException, status  # type: ignore
from fastapi.responses import HTMLResponse, RedirectResponse  # type: ignore
from mysql.connector.errors import IntegrityError  # type: ignore
from pydantic import BaseModel, Field  # type: ignore

import config
import db
from auth.session import create_session
from message.email import account_linked_email

ISSUER = "https://gorkaapi.pl"  # jedyny adres wpisany na sztywno, bez końcowego "/"
PROVIDER = "gorkaapi"           # oauth_accounts.provider (i OAUTH_PROVIDER w .env)
# email jest potrzebny, bo users.email jest NOT NULL i unikalny.
SCOPE = "openid profile email class"
STATE_TTL = timedelta(minutes=10)
LOGIN_CODE_TTL = timedelta(minutes=2)
HTTP_TIMEOUT = 10
_CODE_CHALLENGE_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")  # base64url(SHA-256) bez "="
PURPOSE_LOGIN = "login"
PURPOSE_LINK = "link"


class GorkaTokenRequest(BaseModel):
    code: str = Field(min_length=1, max_length=128)
    code_verifier: str = Field(min_length=43, max_length=128)
    device_name: str | None = None
    device_type: str | None = None


class GorkaVerifyStart(BaseModel):
    app_redirect: str = Field(max_length=255)
    code_challenge: str


class GorkaVerifyComplete(BaseModel):
    code: str = Field(min_length=1, max_length=128)
    code_verifier: str = Field(min_length=43, max_length=128)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _s256(verifier: str) -> str:
    return _b64url(hashlib.sha256(verifier.encode()).digest())


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


@lru_cache(maxsize=1)
def _oidc() -> dict:
    # Wszystkie endpointy bierzemy z discovery (pobierane raz, przy pierwszym logowaniu).
    res = requests.get(f"{ISSUER}/.well-known/openid-configuration", timeout=HTTP_TIMEOUT)
    res.raise_for_status()
    return res.json()


def _error_page(message: str, status_code: int = 400) -> HTMLResponse:
    # Strona dla przeglądarki, gdy nie wiemy, do której aplikacji wrócić
    # (np. ponownie otwarty adres callbacku). Tylko stały tekst, bez danych od użytkownika.
    body = (
        "<!DOCTYPE html><html lang=\"pl\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        f"<title>Logowanie nieudane</title></head><body style=\"font-family:sans-serif;"
        f"padding:2rem;text-align:center\"><h1>Logowanie nieudane</h1><p>{html.escape(message)}</p>"
        "<p>Wróć do aplikacji i spróbuj ponownie.</p></body></html>"
    )
    return HTMLResponse(body, status_code=status_code)


def _app_redirect(app_redirect: str, **params: str) -> RedirectResponse:
    separator = "&" if "?" in app_redirect else "?"
    return RedirectResponse(f"{app_redirect}{separator}{urlencode(params)}", status_code=302)


def _validate_app_params(app_redirect: str, code_challenge: str) -> str | None:
    if app_redirect not in config.GORKA_APP_REDIRECTS:
        return "Nieznany adres powrotu do aplikacji."
    if not _CODE_CHALLENGE_RE.fullmatch(code_challenge):
        return "Nieprawidłowy parametr code_challenge."
    return None


def start_login(app_redirect: str, code_challenge: str):
    """GET /login: nowy `state` i `code_verifier` przy każdym logowaniu, zapis w bazie."""
    error = _validate_app_params(app_redirect, code_challenge)
    if error:
        return _error_page(error)
    return RedirectResponse(_create_request(PURPOSE_LOGIN, None, app_redirect, code_challenge), status_code=302)


def start_verify(user_id: str, data: GorkaVerifyStart) -> dict:
    """POST /verify (Bearer): adres GorkaAPI do otwarcia w przeglądarce systemowej."""
    error = _validate_app_params(data.app_redirect, data.code_challenge)
    if error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=error)
    return {"url": _create_request(PURPOSE_LINK, user_id, data.app_redirect, data.code_challenge)}


def _create_request(purpose: str, user_id: str | None, app_redirect: str, code_challenge: str) -> str:
    verifier = secrets.token_urlsafe(32)
    state = secrets.token_urlsafe(16)
    now = _utcnow()
    with db.cursor() as cursor:
        cursor.execute(
            "INSERT INTO oauth_login_requests "
            "(id, provider, purpose, user_id, state_hash, code_verifier, app_redirect, app_code_challenge, "
            "created_at, expires_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (str(uuid.uuid4()), PROVIDER, purpose, user_id, _hash(state), verifier, app_redirect,
             code_challenge, now, now + STATE_TTL),
        )

    params = {
        "client_id": config.GORKA_CLIENT_ID,
        "response_type": "code",
        "redirect_uri": config.GORKA_REDIRECT_URI,  # co do znaku jak w panelu
        "scope": SCOPE,
        "state": state,
        "code_challenge": _s256(verifier),
        "code_challenge_method": "S256",
    }
    return f"{_oidc()['authorization_endpoint']}?{urlencode(params)}"


def handle_callback(code: str | None, state: str | None, error: str | None, iss: str | None):
    """GET /callback: sprawdza i usuwa `state`, wymienia kod, zapisuje użytkownika po `sub`."""
    if not state:
        return _error_page("Brak parametru state.")

    # Zużycie `state` w transakcji: drugie otwarcie tego samego adresu nic nie znajdzie.
    with db.cursor(transaction=True) as cursor:
        cursor.execute(
            "SELECT id, code_verifier, app_redirect, purpose FROM oauth_login_requests "
            "WHERE state_hash = %s AND provider = %s AND callback_at IS NULL "
            "AND expires_at > UTC_TIMESTAMP(3) FOR UPDATE",
            (_hash(state), PROVIDER),
        )
        row = cursor.fetchone()
        if row is not None:
            cursor.execute(
                "UPDATE oauth_login_requests SET callback_at = UTC_TIMESTAMP(3) WHERE id = %s",
                (row[0],),
            )
    if row is None:
        return _error_page("Link logowania wygasł albo został już użyty.")
    request_id, verifier, app_redirect, purpose = row

    if error:
        # access_denied = uczeń nacisnął "Anuluj" na ekranie zgody.
        return _app_redirect(app_redirect, error="access_denied" if error == "access_denied" else "gorkaapi_error")
    if not code or (iss is not None and iss != ISSUER):
        return _app_redirect(app_redirect, error="gorkaapi_error")

    login_code = secrets.token_urlsafe(32)
    try:
        profile = _fetch_profile(code, verifier)
        if purpose == PURPOSE_LINK:
            # Tylko zapamiętujemy konto szkolne; przypięcie w complete_verify (z Bearerem).
            sql = ("UPDATE oauth_login_requests SET provider_user_id = %s, provider_email = %s, "
                   "login_code_hash = %s, expires_at = %s WHERE id = %s")
            args = (profile["sub"], profile.get("email"), _hash(login_code), _utcnow() + LOGIN_CODE_TTL, request_id)
        else:
            _require_verified_email(profile)
            user_id = _get_or_create_gorka_user(profile)
            sql = ("UPDATE oauth_login_requests SET user_id = %s, login_code_hash = %s, expires_at = %s "
                   "WHERE id = %s")
            args = (user_id, _hash(login_code), _utcnow() + LOGIN_CODE_TTL, request_id)
    except HTTPException as exc:
        code_name = exc.detail["code"] if isinstance(exc.detail, dict) else "gorkaapi_error"
        return _app_redirect(app_redirect, error=code_name)

    with db.cursor() as cursor:
        cursor.execute(sql, args)
    return _app_redirect(app_redirect, code=login_code)


def _fetch_profile(code: str, verifier: str) -> dict:
    # Serwer do serwera. Sekret nigdy nie trafia do aplikacji.
    try:
        res = requests.post(
            _oidc()["token_endpoint"],
            auth=(quote(config.GORKA_CLIENT_ID, safe=""), quote(config.GORKA_CLIENT_SECRET, safe="")),
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": config.GORKA_REDIRECT_URI,
                "code_verifier": verifier,
            },
            timeout=HTTP_TIMEOUT,
        )
        if not res.ok:
            raise _gorka_error()
        tokens = res.json()

        res = requests.get(
            _oidc()["userinfo_endpoint"],
            headers={"Authorization": f"Bearer {tokens['access_token']}"},
            timeout=HTTP_TIMEOUT,
        )
        if not res.ok:
            raise _gorka_error()
        profile = res.json()
    except (requests.RequestException, ValueError, KeyError):
        raise _gorka_error()

    if not profile.get("sub"):
        raise _gorka_error()
    return profile


def _require_verified_email(profile: dict):
    # Tylko logowanie: users.email jest wymagane, a po mailu łączymy konta.
    if not profile.get("email") or profile.get("email_verified") is not True:
        raise HTTPException(status_code=403, detail={"code": "email_not_verified", "message": "Konto GorkaAPI nie ma potwierdzonego adresu email."})


def _gorka_error():
    return HTTPException(status_code=502, detail={"code": "gorkaapi_error", "message": "Logowanie przez GorkaAPI nie powiodło się."})


def _banned():
    return HTTPException(status_code=403, detail={"code": "account_banned", "message": "Twoje konto zostało zbanowane"})


def _get_or_create_gorka_user(profile: dict) -> str:
    # Klucz to `sub` (oauth_accounts.provider_user_id), nigdy email ani username.
    sub, email = profile["sub"], profile["email"]
    with db.cursor() as cursor:
        user_id = _find_gorka_user(cursor, sub)
        if user_id is not None:
            cursor.execute(
                "UPDATE oauth_accounts SET provider_email = %s WHERE provider = %s AND provider_user_id = %s",
                (email, PROVIDER, sub),
            )
            return user_id

    try:
        with db.cursor(transaction=True) as cursor:
            cursor.execute(
                "SELECT id, email_verified_at, is_banned FROM users WHERE email = %s FOR UPDATE",
                (email,),
            )
            existing = cursor.fetchone()

            if existing is not None and existing[2]:
                raise _banned()
            if existing is None:
                user_id = str(uuid.uuid4())
                cursor.execute(
                    "INSERT INTO users (id, email, email_verified_at, is_active) "
                    "VALUES (%s, %s, UTC_TIMESTAMP(3), 1)",
                    (user_id, email),
                )
            elif existing[1] is None:
                # Jak w auth/google.py: niezweryfikowane konto z tym mailem mógł założyć
                # ktokolwiek. Szkoła potwierdziła, że to właściciel adresu, więc przejmuje
                # konto, a hasło ustawione przez nieznaną osobę jest kasowane.
                user_id = existing[0]
                cursor.execute(
                    "UPDATE users SET password_hash = NULL, email_verified_at = UTC_TIMESTAMP(3), "
                    "is_active = 1 WHERE id = %s",
                    (user_id,),
                )
                cursor.execute(
                    "UPDATE otp_codes SET used_at = UTC_TIMESTAMP(3) WHERE user_id = %s AND used_at IS NULL",
                    (user_id,),
                )
            else:
                # Zweryfikowane konto z tym samym (potwierdzonym przez szkołę) mailem:
                # dopinamy do niego GorkaAPI.
                user_id = existing[0]

            cursor.execute(
                "INSERT INTO oauth_accounts (id, user_id, provider, provider_user_id, provider_email) "
                "VALUES (%s, %s, %s, %s, %s)",
                (str(uuid.uuid4()), user_id, PROVIDER, sub, email),
            )
    except IntegrityError as exc:
        if exc.errno != 1062:
            raise
        # Równoległe pierwsze logowanie tym samym kontem GorkaAPI.
        with db.cursor() as cursor:
            user_id = _find_gorka_user(cursor, sub)
        if user_id is None:
            raise
    return user_id


def _find_gorka_user(cursor, sub: str) -> str | None:
    cursor.execute(
        "SELECT u.id, u.is_banned FROM oauth_accounts AS o "
        "JOIN users AS u ON u.id = o.user_id "
        "WHERE o.provider = %s AND o.provider_user_id = %s",
        (PROVIDER, sub),
    )
    user = cursor.fetchone()
    if user is None:
        return None
    user_id, is_banned = user
    if is_banned:
        raise _banned()
    return user_id


def exchange_login_code(data: GorkaTokenRequest, request_user_agent: str | None, request_ip: str | None):
    """POST /token: jednorazowy kod z deep linka + weryfikator aplikacji → nasze tokeny sesji."""
    with db.cursor(transaction=True) as cursor:
        cursor.execute(
            "SELECT id, user_id, app_code_challenge FROM oauth_login_requests "
            "WHERE login_code_hash = %s AND provider = %s AND purpose = %s AND used_at IS NULL "
            "AND expires_at > UTC_TIMESTAMP(3) FOR UPDATE",
            (_hash(data.code), PROVIDER, PURPOSE_LOGIN),
        )
        row = cursor.fetchone()
        if row is not None:
            # Kod jest jednorazowy także przy złym weryfikatorze.
            cursor.execute(
                "UPDATE oauth_login_requests SET used_at = UTC_TIMESTAMP(3) WHERE id = %s",
                (row[0],),
            )
    # Wyjątek dopiero po bloku `with`, żeby zużycie kodu zostało zapisane.
    if row is None or not hmac.compare_digest(_s256(data.code_verifier), row[2]):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Kod logowania jest nieprawidłowy albo wygasł")

    return create_session(
        row[1], request_user_agent, request_ip,
        device_name=data.device_name,
        device_type=data.device_type,
    )


def _conflict(code: str, message: str):
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": code, "message": message})


def complete_verify(user_id: str, data: GorkaVerifyComplete, background_task: BackgroundTasks) -> dict:
    """POST /verify/complete (Bearer): przypina konto GorkaAPI do konta z Bearera.

    Tylko do tego konta: niczego nie szukamy ani nie zakładamy po mailu.
    """
    with db.cursor(transaction=True) as cursor:
        # user_id w warunku: kod z cudzej weryfikacji nic nie da.
        cursor.execute(
            "SELECT id, app_code_challenge, provider_user_id, provider_email FROM oauth_login_requests "
            "WHERE login_code_hash = %s AND provider = %s AND purpose = %s AND user_id = %s "
            "AND used_at IS NULL AND expires_at > UTC_TIMESTAMP(3) FOR UPDATE",
            (_hash(data.code), PROVIDER, PURPOSE_LINK, user_id),
        )
        row = cursor.fetchone()
        if row is not None:
            cursor.execute(
                "UPDATE oauth_login_requests SET used_at = UTC_TIMESTAMP(3) WHERE id = %s",
                (row[0],),
            )
    # Wyjątek dopiero po bloku `with`, żeby zużycie kodu zostało zapisane.
    if row is None or not hmac.compare_digest(_s256(data.code_verifier), row[1]):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Kod weryfikacji jest nieprawidłowy albo wygasł")
    _, _, sub, email = row

    try:
        with db.cursor(transaction=True) as cursor:
            cursor.execute("SELECT state, email FROM users WHERE id = %s FOR UPDATE", (user_id,))
            (state, account_email) = cursor.fetchone()

            cursor.execute(
                "SELECT user_id, provider_user_id FROM oauth_accounts "
                "WHERE provider = %s AND (provider_user_id = %s OR user_id = %s)",
                (PROVIDER, sub, user_id),
            )
            links = cursor.fetchall()
            if any(linked_user != user_id for linked_user, _ in links):
                raise _conflict("GORKAAPI_ALREADY_USED", "To konto GorkaAPI jest już przypisane do innego konta.")
            if any(linked_sub != sub for _, linked_sub in links):
                raise _conflict("GORKAAPI_OTHER_LINKED", "Do tego konta jest już przypisane inne konto GorkaAPI.")

            if not links:
                cursor.execute(
                    "INSERT INTO oauth_accounts (id, user_id, provider, provider_user_id, provider_email) "
                    "VALUES (%s, %s, %s, %s, %s)",
                    (str(uuid.uuid4()), user_id, PROVIDER, sub, email),
                )
            # uncreated_account zostaje: profil założy się z auto-weryfikacją (user/profile.py),
            # admin też zostaje.
            if state == "unverified":
                cursor.execute("UPDATE users SET state = 'verified' WHERE id = %s", (user_id,))
                state = "verified"
    except IntegrityError as exc:
        if exc.errno != 1062:
            raise
        # Równolegle ktoś przypiął to samo konto GorkaAPI.
        raise _conflict("GORKAAPI_ALREADY_USED", "To konto GorkaAPI jest już przypisane do innego konta.")

    if not links:
        background_task.add_task(
            account_linked_email, account_email, "GorkaAPI", email,
            "zresetuj hasło i skontaktuj się z administratorem, żeby usunąć to powiązanie.",
        )
    if state == "uncreated_account":
        message = "Konto GorkaAPI przypisane. Konto zostanie zweryfikowane po założeniu profilu."
    else:
        message = "Konto zweryfikowane przez GorkaAPI"
    return {"message": message, "state": state}
