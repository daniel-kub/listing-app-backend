import pytest

import config
from auth import google
from conftest import error_code


@pytest.fixture
def google_token(monkeypatch):
    def set_token(**claims):
        token = {"aud": config.GOOGLE_CLIENT_IDS[1], "iss": "https://accounts.google.com",
                 "email_verified": True, "sub": "g-1", "email": "jan@example.com", **claims}
        monkeypatch.setattr(google.id_token, "verify_oauth2_token", lambda *args: token)
    return set_token


@pytest.fixture
def google_login(client, google_token):
    def login(**claims):
        google_token(**claims)
        return client.post("/api/auth/google", json={"id_token": "x"})
    return login


@pytest.fixture
def google_link(google_token):
    def link(user, **claims):
        google_token(**claims)
        return user.post("/api/auth/google/link", json={"id_token": "x"})
    return link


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


def test_link_then_login(google_login, google_link, make_user, sql):
    user = make_user("unverified")
    # Mail Google jest inny niż mail konta: liczy się tylko Bearer.
    assert google_link(user, email="inny@example.com").status_code == 200
    assert google_link(user, email="inny@example.com").status_code == 200  # ponownie to samo konto
    assert google_login(email="inny@example.com").status_code == 200
    assert sql("SELECT id, state, password_hash IS NOT NULL AS has_password FROM users") == [
        {"id": user.id, "state": "unverified", "has_password": 1}]
    assert sql("SELECT user_id FROM oauth_accounts") == [{"user_id": user.id}]


def test_link_ignores_account_with_google_email(google_link, make_user, sql):
    owner, user = make_user(email="jan@example.com"), make_user()
    assert google_link(user).status_code == 200
    assert sql("SELECT user_id FROM oauth_accounts") == [{"user_id": user.id}]
    assert owner.get("/api/auth/linked-accounts").json()["accounts"][0]["is_linked"] is False


def test_link_conflicts(google_link, make_user, sql):
    first, second = make_user(), make_user()
    assert google_link(first).status_code == 200
    response = google_link(second)
    assert (response.status_code, error_code(response)) == (409, "GOOGLE_ALREADY_USED")
    response = google_link(first, sub="g-2")
    assert (response.status_code, error_code(response)) == (409, "GOOGLE_OTHER_LINKED")
    assert sql("SELECT user_id, provider_user_id FROM oauth_accounts") == [
        {"user_id": first.id, "provider_user_id": "g-1"}]


def test_link_bad_token(google_link, user, sql):
    response = google_link(user, aud="cudza-aplikacja")
    assert (response.status_code, error_code(response)) == (400, "INVALID_GOOGLE_TOKEN")
    assert sql("SELECT id FROM oauth_accounts") == []


def test_linked_accounts(google_link, make_user, sql):
    user = make_user("uncreated_account", password=None)
    empty = {"is_linked": False, "can_unlink": False, "email": None, "linked_at": None}
    assert user.get("/api/auth/linked-accounts").json() == {"has_password": False, "accounts": [
        {"provider": "google", **empty}, {"provider": "gorkaapi", **empty}]}

    google_link(user)
    assert user.get("/api/auth/linked-accounts").json()["accounts"][0]["can_unlink"] is False  # jedyna metoda
    sql("INSERT INTO oauth_accounts (user_id, provider, provider_user_id, provider_email) "
        "VALUES (%s, 'gorkaapi', 's-1', 'uczen@example.com')", (user.id,))
    accounts = user.get("/api/auth/linked-accounts").json()["accounts"]
    assert [(a["provider"], a["is_linked"], a["email"]) for a in accounts] == [
        ("google", True, "jan@example.com"), ("gorkaapi", True, "uczen@example.com")]
    assert all(a["linked_at"] for a in accounts)
    assert [a["can_unlink"] for a in accounts] == [True, False]
    assert make_user().get("/api/auth/linked-accounts").json()["has_password"] is True


def test_link_sends_one_email_to_account_owner(google_link, make_user, outbox):
    user, other = make_user(), make_user()
    google_link(user)
    google_link(user)  # już podpięte
    google_link(other)  # 409
    [mail] = outbox
    assert mail.to == user.email
    assert "Google (jan@example.com)" in mail.text and "Google (jan@example.com)" in mail.html


def test_unlink(google_login, google_link, user, make_user, sql):
    other = make_user()
    google_link(other, sub="g-2")
    google_link(user, email="inny@example.com")
    foreign = google_login(email="inny@example.com").json()["access_token"]
    assert user.delete("/api/auth/google/link").status_code == 200
    # Bieżąca sesja zostaje, a ta z odpiętego konta Google znika.
    assert user.get("/api/user/me").status_code == 200
    assert user.get("/api/user/me", headers={"Authorization": f"Bearer {foreign}"}).status_code == 401
    assert other.get("/api/user/me").status_code == 200
    assert sql("SELECT user_id FROM oauth_accounts") == [{"user_id": other.id}]
    response = user.delete("/api/auth/google/link")
    assert (response.status_code, error_code(response)) == (404, "GOOGLE_NOT_LINKED")
    assert google_link(user, sub="g-3").status_code == 200  # można podpiąć inne


def test_cannot_unlink_last_login_method(google_link, make_user, sql):
    user = make_user(password=None)
    google_link(user)
    response = user.delete("/api/auth/google/link")
    assert (response.status_code, error_code(response)) == (409, "LAST_LOGIN_METHOD")
    sql("INSERT INTO oauth_accounts (user_id, provider, provider_user_id) VALUES (%s, 'gorkaapi', 's-1')", (user.id,))
    assert user.delete("/api/auth/google/link").status_code == 200
    assert sql("SELECT provider FROM oauth_accounts") == [{"provider": "gorkaapi"}]
