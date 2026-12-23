"""Środowisko testów: osobna baza MySQL w Dockerze, sztuczne sekrety, brak sieci i maili.

`.env` nie jest czytany: load_dotenv jest wyłączone, a wszystkie zmienne ustawiamy tutaj,
zanim cokolwiek zaimportuje `config`.
"""
import io
import os
import re
import shutil
import socket
import subprocess
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path

import bcrypt
import dotenv
import pytest
from mysql.connector import pooling

TEST_DB = "listing_app_test"
# Inny port = osobna baza, np. gdy na 3307 działa już coś innego (testy kasują dane!).
TEST_PORT = int(os.environ.get("TEST_DB_PORT", 3307))
AUTO_VERIFY_DOMAIN = "szkola.example.com"
_COMPOSE = [
    "docker", "compose", "-p", "listing-app-test" if TEST_PORT == 3307 else f"listing-app-test-{TEST_PORT}", "-f",
    str(Path(__file__).parent.parent / "db-docker" / "docker-compose.test.yml"),
]
_UPLOADS = tempfile.mkdtemp(prefix="listing-app-test-")

dotenv.load_dotenv = lambda *args, **kwargs: False
os.environ.update(
    DB_HOST="127.0.0.1", DB_USER="test", DB_PASSWORD="test", DB_DB=TEST_DB,
    RESEND_API_KEY="", EMAIL_SMTP="smtp.example.com", EMAIL_NAME="app@example.com", EMAIL_PASSWORD="x", EMAIL_PORT="465",
    EMAIL_WITH_AUTO_VERIFY=AUTO_VERIFY_DOMAIN, OAUTH_PROVIDER="gorkaapi",
    OTP_SECRET="test-otp-secret-" * 3, JWT_SECRET="test-jwt-secret-" * 3,
    GOOGLE_CLIENT_IDS="google-client-1,google-client-2",
    GORKA_CLIENT_ID="gorka-id", GORKA_CLIENT_SECRET="gorka-secret",
    GORKA_REDIRECT_URI="http://localhost:8000/api/auth/gorkaapi/callback",
    GORKA_APP_REDIRECTS="listingapp://auth",
    UPLOAD_DIR=_UPLOADS, AI_VERIFICATION_MODE="true", ANTHROPIC_API_KEY="test-key", FCM_SERVICE_ACCOUNT="",
)

# Tani bcrypt, żeby testy były szybkie.
_real_gensalt = bcrypt.gensalt
bcrypt.gensalt = lambda *args, **kwargs: _real_gensalt(4)

_started_db = False


def _port_open() -> bool:
    with socket.socket() as probe:
        return probe.connect_ex(("127.0.0.1", TEST_PORT)) == 0


def pytest_configure(config):
    global _started_db
    if not _port_open():
        _started_db = True
        subprocess.run([*_COMPOSE, "up", "-d", "--wait"], check=True, capture_output=True)

    # db.py nie ma ustawienia portu, a baza testowa celowo stoi na innym niż lokalna.
    real_pool = pooling.MySQLConnectionPool
    pooling.MySQLConnectionPool = lambda **kwargs: real_pool(**kwargs, port=TEST_PORT)
    try:
        import db  # noqa: F401
    finally:
        pooling.MySQLConnectionPool = real_pool


def pytest_unconfigure(config):
    shutil.rmtree(_UPLOADS, ignore_errors=True)
    if _started_db:
        subprocess.run([*_COMPOSE, "down", "-v"], check=False, capture_output=True)


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    real_connect = socket.socket.connect

    def connect(self, address):
        if isinstance(address, tuple) and address[0] not in ("127.0.0.1", "::1", "localhost"):
            raise AssertionError(f"Test próbował połączyć się z {address}")
        return real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", connect)


@pytest.fixture(autouse=True)
def _clean_state():
    yield
    import db
    from auth import change_password, login
    from auth.gorkaapi import _oidc
    from chat import conversations
    from report import create as report_create

    with db.cursor() as cursor:
        cursor.execute("SELECT DATABASE()")
        assert cursor.fetchone()[0] == TEST_DB
        cursor.execute("DELETE FROM users")  # reszta znika kaskadowo
        cursor.execute("DELETE FROM oauth_login_requests")
    for limiter in (login._ip_limiter, login._failure_limiter, change_password._failure_limiter,
                    conversations._message_limiter, conversations._conversation_limiter,
                    conversations._image_limiter, report_create._limiter):
        limiter._hits.clear()
    _oidc.cache_clear()
    for path in Path(_UPLOADS).rglob("*"):
        if path.is_file():
            path.unlink()


@dataclass
class Mail:
    to: str
    subject: str
    text: str
    html: str

    @property
    def code(self) -> str:
        return re.search(r"\b\d{6}\b", self.text).group()


@pytest.fixture(autouse=True)
def outbox(monkeypatch):
    """Maile zamiast wysyłki trafiają na tę listę."""
    import message.email

    mails: list[Mail] = []
    monkeypatch.setattr(message.email, "_send", lambda *args: mails.append(Mail(*args)))
    return mails


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    import main

    # Bez `with`: lifespan (sprzątanie, weryfikacja w tle) nie startuje.
    return TestClient(main.app, follow_redirects=False)


@pytest.fixture
def sql():
    """sql("SELECT ...", params) → lista słowników; dla innych zapytań liczba wierszy."""
    import db

    def execute(query, params=()):
        with db.cursor(dictionary=True) as cursor:
            cursor.execute(query, params)
            return cursor.fetchall() if cursor.with_rows else cursor.rowcount

    return execute


class User:
    def __init__(self, client, user_id, email, password):
        from auth.session import create_session

        self.client, self.id, self.email, self.password = client, user_id, email, password
        self.tokens = create_session(user_id, "pytest", "127.0.0.1")

    @property
    def headers(self):
        return {"Authorization": f"Bearer {self.tokens['access_token']}"}

    def request(self, method, url, **kwargs):
        return self.client.request(method, url, headers={**self.headers, **kwargs.pop("headers", {})}, **kwargs)

    def get(self, url, **kwargs):
        return self.request("GET", url, **kwargs)

    def post(self, url, **kwargs):
        return self.request("POST", url, **kwargs)

    def put(self, url, **kwargs):
        return self.request("PUT", url, **kwargs)

    def patch(self, url, **kwargs):
        return self.request("PATCH", url, **kwargs)

    def delete(self, url, **kwargs):
        return self.request("DELETE", url, **kwargs)


@pytest.fixture
def make_user(client, sql):
    from auth.passwords import hash_password

    def make(state="verified", *, email=None, password="haslo-testowe", active=True) -> User:
        user_id = str(uuid.uuid4())
        email = email or f"{user_id}@example.com"
        sql(
            "INSERT INTO users (id, email, password_hash, state, is_active, email_verified_at) "
            "VALUES (%s, %s, %s, %s, %s, IF(%s, UTC_TIMESTAMP(3), NULL))",
            (user_id, email, hash_password(password) if password else None, state, active, active),
        )
        return User(client, user_id, email, password)

    return make


@pytest.fixture
def user(make_user):
    return make_user()


@pytest.fixture
def make_listing(sql):
    """Ogłoszenie wstawione prosto do bazy (bez plików zdjęć). Kolejne są coraz nowsze."""
    import json

    counter = iter(range(1, 1000))

    def make(author, name="Ogłoszenie", *, price=10, category_id=9, description=None,
             status="accepted", filters=None, attempts=0) -> str:
        listing_id = str(uuid.uuid4())
        sql(
            "INSERT INTO listings (id, user_id, name, price, category_id, description, verification_status, "
            "verification_attempts, created_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, UTC_TIMESTAMP(3) - INTERVAL 1 HOUR + INTERVAL %s SECOND)",
            (listing_id, author.id, name, price, category_id, description, status, attempts, next(counter)),
        )
        for filter_id, value in (filters or {}).items():
            sql("INSERT INTO listing_filters VALUES (%s, %s, %s)",
                (listing_id, filter_id, json.dumps(value, ensure_ascii=False)))
        return listing_id

    return make


@pytest.fixture
def image():
    """image(szerokość, wysokość, format) → bajty zdjęcia."""
    from PIL import Image

    def make(width=40, height=30, fmt="JPEG", mode="RGB", **save_options) -> bytes:
        out = io.BytesIO()
        Image.new(mode, (width, height)).save(out, fmt, **save_options)
        return out.getvalue()

    return make


@pytest.fixture
def uploaded():
    """uploaded("listings") → nazwy plików zapisanych na dysku."""
    return lambda directory: {path.name for path in (Path(_UPLOADS) / directory).glob("*")}


def error_code(response) -> str:
    return response.json()["detail"]["code"]
