"""Rzeczy wspólne: dostęp do endpointów, sprzątanie, limiter, maile, start aplikacji."""
import smtplib
from types import SimpleNamespace

import pytest
import requests

import config
import maintenance
from auth import rate_limit
from message import email as mailer

REAL_SEND = mailer._send  # zanim fixture `outbox` go podmieni

PUBLIC = {
    "/api/auth/login", "/api/auth/google", "/api/auth/gorkaapi/login", "/api/auth/gorkaapi/callback",
    "/api/auth/gorkaapi/token", "/api/auth/register", "/api/auth/verify-email", "/api/auth/register/new-otp",
    "/api/auth/reset-password", "/api/auth/reset-password/verify", "/api/auth/session_token",
    "/api/admin/login",
}
# Dostępne po zalogowaniu w każdym stanie konta.
ANY_STATE = {
    "/api/auth/logout", "/api/auth/logout/device", "/api/auth/change-password",
    "/api/auth/delete-account", "/api/auth/delete-account/confirm",
    "/api/auth/gorkaapi/verify", "/api/auth/gorkaapi/verify/complete",
    "/api/auth/linked-accounts", "/api/auth/google/link",
    "/api/user/class", "/api/user/profile", "/api/user/profile/avatar",
}


def endpoints(client):
    for path, methods in client.get("/openapi.json").json()["paths"].items():
        for method in methods:
            yield method.upper(), path


def test_everything_else_requires_login(client):
    """Nowy endpoint bez logowania musi zostać świadomie dopisany do PUBLIC."""
    checked = [(m, p) for m, p in endpoints(client) if p not in PUBLIC]
    assert len(checked) > 10
    open_ones = [(m, p) for m, p in checked if client.request(m, p.replace("{", "").replace("}", "")).status_code != 401]
    assert open_ones == []


def test_everything_else_requires_verified_account(client, make_user):
    user = make_user("unverified")
    checked = [(m, p) for m, p in endpoints(client) if p not in PUBLIC | ANY_STATE]
    open_ones = [(m, p) for m, p in checked if user.request(m, p.replace("{", "").replace("}", "")).status_code != 403]
    assert checked and open_ones == []


def test_app_starts(monkeypatch, user, make_listing, sql):
    from fastapi.testclient import TestClient

    import main
    monkeypatch.setattr(config, "AI_VERIFICATION_MODE", False)
    make_listing(user, status="pending")
    with TestClient(main.app) as client:
        assert client.get("/openapi.json").status_code == 200
    assert sql("SELECT verification_status AS s FROM listings") == [{"s": "accepted"}]


def test_media_has_no_path_traversal(client):
    for path in ("/media/listings/..%2f..%2fconfig.py", "/media/avatars/%2e%2e/%2e%2e/config.py", "/media/listings/"):
        assert client.get(path).status_code == 404


def test_cleanup(make_user, sql):
    keep, expired, revoked = make_user(), make_user(), make_user()
    sql("UPDATE sessions SET expires_at = UTC_TIMESTAMP(3) - INTERVAL 31 DAY WHERE user_id = %s", (expired.id,))
    sql("UPDATE sessions SET revoked_at = UTC_TIMESTAMP(3) - INTERVAL 31 DAY WHERE user_id = %s", (revoked.id,))
    for hours in (1, 25):
        sql("INSERT INTO otp_codes (user_id, purpose, code_hash, expires_at, created_at) "
            "VALUES (%s, 'register', 'x', UTC_TIMESTAMP(3), UTC_TIMESTAMP(3) - INTERVAL %s HOUR)", (keep.id, hours))
        sql("INSERT INTO oauth_login_requests (provider, state_hash, code_verifier, app_redirect, app_code_challenge, "
            "expires_at, created_at) VALUES ('gorkaapi', %s, 'x', 'x', 'x', UTC_TIMESTAMP(3), "
            "UTC_TIMESTAMP(3) - INTERVAL %s HOUR)", (str(hours), hours))
    assert maintenance.cleanup_expired() == (2, 1, 1)
    assert sql("SELECT user_id FROM sessions") == [{"user_id": keep.id}]


def test_rate_limiter_window(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(rate_limit.time, "monotonic", lambda: now[0])
    limiter = rate_limit.SlidingWindowLimiter(limit=2, window_seconds=60)
    limiter.hit("a")
    now[0] += 30
    limiter.hit("a")
    assert limiter.retry_after("a") == 31 and limiter.retry_after("b") == 0
    now[0] += 31
    assert limiter.retry_after("a") == 0
    limiter.hit("a")
    limiter.reset("a")
    assert limiter.retry_after("a") == 0


@pytest.mark.parametrize("port, smtp_class", [(465, "SMTP_SSL"), (587, "SMTP")])
def test_email_message(monkeypatch, port, smtp_class):
    sent = []

    class FakeSMTP:
        def __init__(self, server, port, **kwargs):
            self.calls = []

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def ehlo(self):
            pass

        def starttls(self, **kwargs):
            self.calls.append("tls")

        def login(self, *args):
            self.calls.append("login")

        def send_message(self, mail):
            sent.append((self.calls, mail))

    monkeypatch.setattr(smtplib, smtp_class, FakeSMTP)
    monkeypatch.setattr(mailer, "_send", REAL_SEND)
    monkeypatch.setattr(config, "EMAIL_PORT", port)
    mailer.register_email("jan@example.com", "012345", 10)
    [(calls, mail)] = sent
    assert calls == (["login"] if port == 465 else ["tls", "login"])
    assert mail["To"] == "jan@example.com"
    for part in ("plain", "html"):
        assert "012345" in mail.get_body((part,)).get_content()


def test_email_errors_are_wrapped(monkeypatch):
    def refuse(*args, **kwargs):
        raise smtplib.SMTPAuthenticationError(535, b"nie")
    monkeypatch.setattr(smtplib, "SMTP_SSL", refuse)
    with pytest.raises(RuntimeError, match="535"):
        REAL_SEND("a@example.com", "s", "t", "h")


def test_email_through_resend(monkeypatch):
    sent = []

    def post(url, **kwargs):
        sent.append((url, kwargs))
        return SimpleNamespace(ok=True)

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(mailer, "_send", REAL_SEND)
    monkeypatch.setattr(config, "RESEND_API_KEY", "re_test")
    monkeypatch.setattr(config, "EMAIL_FROM", "app@example.com")
    mailer.register_email("jan@example.com", "012345", 10)
    [(url, kwargs)] = sent
    assert url == "https://api.resend.com/emails"
    assert kwargs["headers"]["Authorization"] == "Bearer re_test"
    mail = kwargs["json"]
    assert mail["from"] == f"{mailer.APP_NAME} <app@example.com>" and mail["to"] == ["jan@example.com"]
    assert "012345" in mail["text"] and "012345" in mail["html"]


def test_resend_errors_are_wrapped(monkeypatch):
    monkeypatch.setattr(config, "RESEND_API_KEY", "re_test")
    monkeypatch.setattr(requests, "post", lambda *args, **kwargs: SimpleNamespace(
        ok=False, status_code=403, text="The example.com domain is not verified."))
    with pytest.raises(RuntimeError, match="403.*not verified"):
        REAL_SEND("a@example.com", "s", "t", "h")

    def refuse(*args, **kwargs):
        raise requests.ConnectionError("brak sieci")
    monkeypatch.setattr(requests, "post", refuse)
    with pytest.raises(RuntimeError, match="Resend"):
        REAL_SEND("a@example.com", "s", "t", "h")
