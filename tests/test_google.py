import pytest

import config
from auth import google


@pytest.fixture
def google_login(client, monkeypatch):
    def login(**claims):
        token = {"aud": config.GOOGLE_CLIENT_IDS[1], "iss": "https://accounts.google.com",
                 "email_verified": True, "sub": "g-1", "email": "jan@example.com", **claims}
        monkeypatch.setattr(google.id_token, "verify_oauth2_token", lambda *args: token)
        return client.post("/api/auth/google", json={"id_token": "x"})
    return login


def test_first_login_creates_account_and_next_reuses_it(google_login, sql):
    assert google_login().status_code == 200
    assert google_login(email="zmieniony@example.com").status_code == 200  # liczy się `sub`
    [row] = sql("SELECT email, is_active, password_hash, state FROM users")
    assert row == {"email": "jan@example.com", "is_active": 1, "password_hash": None, "state": "uncreated_account"}


@pytest.mark.parametrize("claims", [
    {"aud": "cudza-aplikacja"}, {"iss": "https://zly.example.com"}, {"email_verified": False},
])
def test_bad_claims(google_login, sql, claims):
    assert google_login(**claims).status_code == 401
    assert sql("SELECT id FROM users") == []


def test_invalid_signature(client, monkeypatch):
    def fail(*args):
        raise ValueError
    monkeypatch.setattr(google.id_token, "verify_oauth2_token", fail)
    assert client.post("/api/auth/google", json={"id_token": "x"}).status_code == 401


def test_takes_over_unverified_account(client, google_login, make_user, sql):
    squatter = make_user("uncreated_account", active=False)
    assert google_login(email=squatter.email).status_code == 200
    [row] = sql("SELECT id, password_hash, is_active FROM users")
    assert row == {"id": squatter.id, "password_hash": None, "is_active": 1}
    response = client.post("/api/auth/login", json={"email": squatter.email, "password": squatter.password})
    assert response.status_code == 401


def test_verified_account_is_not_linked(google_login, user, sql):
    assert google_login(email=user.email).status_code == 409
    assert sql("SELECT id FROM oauth_accounts") == []


def test_banned(google_login, sql):
    google_login()
    sql("UPDATE users SET is_banned = 1")
    assert google_login().status_code == 403
    assert google_login(sub="inne-konto-google").status_code == 403
