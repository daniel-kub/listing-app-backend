from urllib.parse import parse_qs, urlsplit

import pytest

import config
from auth import gorkaapi
from conftest import error_code

BASE = "/api/auth/gorkaapi"
APP = "listingapp://auth"
VERIFIER = "a" * 43
CHALLENGE = gorkaapi._s256(VERIFIER)


class Response:
    def __init__(self, body, ok=True):
        self.body, self.ok = body, ok

    def json(self):
        return self.body

    def raise_for_status(self):
        pass


class FakeGorka:
    """Udaje serwer GorkaAPI: discovery, token i userinfo."""

    def __init__(self):
        self.profile = {"sub": "s-1", "email": "uczen@example.com", "email_verified": True}
        self.token_ok = True
        self.token_calls = []

    def get(self, url, **kwargs):
        if url.endswith("openid-configuration"):
            return Response({"authorization_endpoint": "https://gorka/auth", "token_endpoint": "https://gorka/token",
                             "userinfo_endpoint": "https://gorka/me"})
        assert kwargs["headers"] == {"Authorization": "Bearer gorka-access"}
        return Response(self.profile)

    def post(self, url, **kwargs):
        self.token_calls.append(kwargs)
        return Response({"access_token": "gorka-access"}, self.token_ok)


@pytest.fixture
def gorka(monkeypatch):
    fake = FakeGorka()
    monkeypatch.setattr(gorkaapi.requests, "get", fake.get)
    monkeypatch.setattr(gorkaapi.requests, "post", fake.post)
    return fake


def query(url):
    return {key: values[0] for key, values in parse_qs(urlsplit(url).query).items()}


def start(client):
    response = client.get(f"{BASE}/login", params={"app_redirect": APP, "code_challenge": CHALLENGE})
    assert response.status_code == 302, response.text
    return query(response.headers["location"])


def callback(client, state, **params):
    response = client.get(f"{BASE}/callback", params={"state": state, **({"code": "gorka-code"} | params)})
    assert response.status_code == 302, response.text
    assert response.headers["location"].startswith(APP + "?")
    return query(response.headers["location"])


def token(client, code, verifier=VERIFIER):
    return client.post(f"{BASE}/token", json={"code": code, "code_verifier": verifier})


def full_login(client):
    return token(client, callback(client, start(client)["state"])["code"])


def verify_code(client, user):
    response = user.post(f"{BASE}/verify", json={"app_redirect": APP, "code_challenge": CHALLENGE})
    assert response.status_code == 200, response.text
    return callback(client, query(response.json()["url"])["state"])["code"]


def complete(user, code, verifier=VERIFIER):
    return user.post(f"{BASE}/verify/complete", json={"code": code, "code_verifier": verifier})


def test_login_flow(client, gorka, sql):
    params = start(client)
    assert params["redirect_uri"] == config.GORKA_REDIRECT_URI
    assert params["code_challenge"] != CHALLENGE  # serwer ma własne PKCE
    code = callback(client, params["state"])["code"]

    [call] = gorka.token_calls
    assert call["auth"] == ("gorka-id", "gorka-secret")
    assert gorkaapi._s256(call["data"]["code_verifier"]) == params["code_challenge"]

    tokens = token(client, code).json()
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    assert client.get("/api/user/class", headers=headers).status_code == 200
    assert token(client, code).status_code == 400  # kod jednorazowy
    assert full_login(client).status_code == 200
    assert len(sql("SELECT id FROM users")) == 1


@pytest.mark.parametrize("params", [
    {"app_redirect": "zla://auth", "code_challenge": CHALLENGE},
    {"app_redirect": APP + "/dalej", "code_challenge": CHALLENGE},
    {"app_redirect": APP, "code_challenge": "za-krotki"},
])
def test_invalid_app_params(client, user, gorka, params):
    assert client.get(f"{BASE}/login", params=params).status_code == 400
    assert user.post(f"{BASE}/verify", json=params).status_code == 422


def test_state_is_single_use_and_expires(client, gorka, sql):
    state = start(client)["state"]
    callback(client, state)
    again = lambda s: client.get(f"{BASE}/callback", params={"state": s, "code": "x"}).status_code
    assert again(state) == 400
    assert again("nieznany") == 400
    assert client.get(f"{BASE}/callback").status_code == 400
    expired = start(client)["state"]
    sql("UPDATE oauth_login_requests SET expires_at = UTC_TIMESTAMP(3) - INTERVAL 1 SECOND")
    assert again(expired) == 400


def test_wrong_verifier_burns_the_code(client, gorka):
    code = callback(client, start(client)["state"])["code"]
    assert token(client, code, "b" * 43).status_code == 400
    assert token(client, code).status_code == 400


def test_expired_login_code(client, gorka, sql):
    code = callback(client, start(client)["state"])["code"]
    sql("UPDATE oauth_login_requests SET expires_at = UTC_TIMESTAMP(3) - INTERVAL 1 SECOND")
    assert token(client, code).status_code == 400


def test_callback_errors(client, gorka, sql):
    assert callback(client, start(client)["state"], error="access_denied") == {"error": "access_denied"}
    assert callback(client, start(client)["state"], error="cokolwiek") == {"error": "gorkaapi_error"}
    assert callback(client, start(client)["state"], iss="https://zly.example.com") == {"error": "gorkaapi_error"}
    gorka.token_ok = False
    assert callback(client, start(client)["state"]) == {"error": "gorkaapi_error"}
    gorka.token_ok = True
    gorka.profile["email_verified"] = False
    assert callback(client, start(client)["state"]) == {"error": "email_not_verified"}
    assert sql("SELECT id FROM users") == []


def test_login_links_accounts_by_email(client, gorka, make_user, sql):
    verified = make_user(email="uczen@example.com")
    assert full_login(client).status_code == 200
    [row] = sql("SELECT id, password_hash FROM users")
    assert row["id"] == verified.id and row["password_hash"]


def test_login_takes_over_unverified_account(client, gorka, make_user, sql):
    squatter = make_user("uncreated_account", email="uczen@example.com", active=False)
    assert full_login(client).status_code == 200
    assert sql("SELECT id, password_hash FROM users") == [{"id": squatter.id, "password_hash": None}]


def test_banned_login(client, gorka, sql):
    full_login(client)
    sql("UPDATE users SET is_banned = 1")
    assert callback(client, start(client)["state"]) == {"error": "account_banned"}


def test_verify_links_only_bearer_account(client, gorka, make_user, sql):
    same_email = make_user(email="uczen@example.com")
    user = make_user("unverified")
    code = verify_code(client, user)
    assert sql("SELECT id FROM oauth_accounts") == []  # sam callback niczego nie przypina
    response = complete(user, code)
    assert (response.status_code, response.json()["state"]) == (200, "verified")
    assert sql("SELECT user_id FROM oauth_accounts") == [{"user_id": user.id}]
    assert user.get("/api/user/me").status_code == 200
    assert complete(user, code).status_code == 400
    assert same_email.id != user.id


def test_verify_code_is_useless_elsewhere(client, gorka, make_user):
    victim, attacker = make_user("unverified"), make_user("unverified")
    code = verify_code(client, attacker)
    assert complete(victim, code).status_code == 400
    assert token(client, code).status_code == 400  # kod weryfikacji nie loguje
    login_code = callback(client, start(client)["state"])["code"]
    assert complete(victim, login_code).status_code == 400


def test_verify_conflicts(client, gorka, make_user):
    first, second = make_user("unverified"), make_user("unverified")
    assert complete(first, verify_code(client, first)).status_code == 200
    assert complete(first, verify_code(client, first)).status_code == 200  # to samo konto ponownie
    response = complete(second, verify_code(client, second))
    assert (response.status_code, error_code(response)) == (409, "GORKAAPI_ALREADY_USED")
    gorka.profile["sub"] = "s-2"
    response = complete(first, verify_code(client, first))
    assert (response.status_code, error_code(response)) == (409, "GORKAAPI_OTHER_LINKED")
    assert second.get("/api/user/me").status_code == 403


def test_verify_before_profile(client, gorka, make_user):
    user = make_user("uncreated_account")
    assert complete(user, verify_code(client, user)).json()["state"] == "uncreated_account"
    body = {"username": "uczen", "first_name": "Jan", "last_name": "Nowak", "class_id": 1}
    assert user.post("/api/user/profile", json=body).json()["state"] == "verified"


def test_verify_sends_one_email_to_account_owner(client, gorka, make_user, outbox):
    user = make_user("unverified")
    complete(user, verify_code(client, user))
    complete(user, verify_code(client, user))  # już podpięte
    [mail] = outbox
    assert mail.to == user.email
    assert "GorkaAPI (uczen@example.com)" in mail.text
