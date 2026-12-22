from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import jwt
import pytest

import config
from conftest import error_code

ME = "/api/user/me"
CLASSES = "/api/user/class"


def refresh(client, token):
    return client.post("/api/auth/session_token", headers={"refresh-token": token})


def login(client, email, password, **extra):
    return client.post("/api/auth/login", json={"email": email, "password": password, **extra})


def test_login(client, user, sql):
    response = login(client, user.email.upper(), user.password, device_name="Galaxy S22", device_type="android")
    assert response.status_code == 200
    tokens = response.json()
    assert (tokens["token_type"], tokens["expires_in"]) == ("bearer", 900)
    assert client.get(ME, headers={"Authorization": f"Bearer {tokens['access_token']}"}).json()["id"] == user.id
    [row] = sql("SELECT * FROM sessions WHERE device_name = 'Galaxy S22'")
    assert row["device_type"] == "android"
    assert tokens["refresh_token"] not in row.values()  # w bazie tylko hash


def test_wrong_password_reveals_nothing(client, user, make_user, sql):
    banned, inactive, oauth = make_user(), make_user(active=False), make_user(password=None)
    sql("UPDATE users SET is_banned = 1 WHERE id = %s", (banned.id,))
    answers = {(r.status_code, r.text) for r in (
        login(client, email, "zle-haslo-123")
        for email in (user.email, banned.email, inactive.email, oauth.email, "nieznany@example.com")
    )}
    assert len(answers) == 1 and answers.pop()[0] == 401
    assert login(client, banned.email, banned.password).status_code == 403
    assert login(client, inactive.email, inactive.password).status_code == 403


def test_login_failure_limit_is_per_email(client, user, make_user):
    other = make_user()
    for _ in range(5):
        assert login(client, user.email, "zle").status_code == 401
    response = login(client, user.email.upper(), user.password)
    assert response.status_code == 429 and int(response.headers["Retry-After"]) > 0
    assert login(client, other.email, other.password).status_code == 200


def test_successful_login_resets_failure_limit(client, user):
    for _ in range(2):
        for _ in range(4):
            login(client, user.email, "zle")
        assert login(client, user.email, user.password).status_code == 200


def test_login_limit_per_ip(client):
    codes = [login(client, f"{i}@example.com", "zle").status_code for i in range(31)]
    assert codes == [401] * 30 + [429]


@pytest.mark.xfail(strict=True, reason="BŁĄD: za długi User-Agent / device_name daje 500 (kolumny 512 i 100 znaków)")
@pytest.mark.parametrize("headers, extra", [
    ({"User-Agent": "x" * 600}, {}),
    ({}, {"device_name": "x" * 200}),
], ids=["user-agent", "device_name"])
def test_long_device_description(client, user, headers, extra):
    response = client.post("/api/auth/login", headers=headers,
                           json={"email": user.email, "password": user.password, **extra})
    assert response.status_code in (200, 422)


def test_refresh_rotates_token(client, user):
    first = refresh(client, user.tokens["refresh_token"])
    assert first.status_code == 200
    second = refresh(client, first.json()["refresh_token"])
    assert second.status_code == 200
    assert len({user.tokens["refresh_token"], first.json()["refresh_token"], second.json()["refresh_token"]}) == 3


def test_reused_token_within_grace_period(client, user):
    refresh(client, user.tokens["refresh_token"])
    assert refresh(client, user.tokens["refresh_token"]).status_code == 401
    assert user.get(ME).status_code == 200


def test_reused_token_later_revokes_session(client, user, sql):
    new = refresh(client, user.tokens["refresh_token"]).json()
    sql("UPDATE sessions SET rotated_at = rotated_at - INTERVAL 31 SECOND")
    assert refresh(client, user.tokens["refresh_token"]).status_code == 401
    assert user.get(ME).status_code == 401
    assert refresh(client, new["refresh_token"]).status_code == 401


def test_parallel_refresh_succeeds_once(client, user):
    with ThreadPoolExecutor(4) as pool:
        codes = sorted(pool.map(lambda _: refresh(client, user.tokens["refresh_token"]).status_code, range(4)))
    assert codes == [200, 401, 401, 401]
    assert user.get(ME).status_code == 200


def test_refresh_rejects_unknown_expired_and_banned(client, user, sql):
    assert refresh(client, "nieznany").status_code == 401
    sql("UPDATE users SET is_banned = 1")
    assert refresh(client, user.tokens["refresh_token"]).status_code == 401
    sql("UPDATE users SET is_banned = 0")
    sql("UPDATE sessions SET expires_at = UTC_TIMESTAMP(3) - INTERVAL 1 SECOND")
    assert refresh(client, user.tokens["refresh_token"]).status_code == 401
    assert user.get(ME).status_code == 401


def test_forged_and_expired_jwt(client, user):
    payload = jwt.decode(user.tokens["access_token"], config.JWT_SECRET, algorithms=["HS256"])
    past = datetime.now(timezone.utc) - timedelta(seconds=5)
    tokens = [
        "smieci",
        jwt.encode(payload, "x" * 40, algorithm="HS256"),
        jwt.encode(payload, None, algorithm="none"),
        jwt.encode({**payload, "exp": past}, config.JWT_SECRET, algorithm="HS256"),
    ]
    for token in tokens:
        assert client.get(ME, headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_ban_works_immediately(user, sql):
    assert user.get(ME).status_code == 200
    sql("UPDATE users SET is_banned = 1")
    assert user.get(ME).status_code == 401


@pytest.mark.parametrize("state, code", [
    ("uncreated_account", "ACCOUNT_NOT_CREATED"), ("unverified", "ACCOUNT_NOT_VERIFIED"),
])
def test_account_state_blocks_app(make_user, state, code):
    user = make_user(state)
    response = user.get(ME)
    assert (response.status_code, error_code(response)) == (403, code)
    assert user.get(CLASSES).status_code == 200
    assert user.delete("/api/auth/logout").status_code == 200


def test_admin_has_access(make_user):
    assert make_user("admin").get(ME).status_code == 200


def test_logout(client, user):
    assert user.delete("/api/auth/logout").status_code == 200
    assert user.get(ME).status_code == 401
    assert refresh(client, user.tokens["refresh_token"]).status_code == 401


def test_devices_and_remote_logout(client, user, make_user):
    second = login(client, user.email, user.password, device_name="Laptop").json()
    devices = user.get("/api/user/devices").json()
    assert len(devices) == 2 and sum(d["is_this_device"] for d in devices) == 1
    [laptop] = [d for d in devices if d["device_name"] == "Laptop"]

    url, header = "/api/auth/logout/device", {"session-id": laptop["id"]}
    assert make_user().delete(url, headers=header).status_code == 404  # cudza sesja
    assert user.delete(url, headers=header).status_code == 200
    assert user.delete(url, headers=header).status_code == 404
    assert client.get(ME, headers={"Authorization": f"Bearer {second['access_token']}"}).status_code == 401
    [laptop] = [d for d in user.get("/api/user/devices").json() if d["device_name"] == "Laptop"]
    assert laptop["is_logged_out"] is True
