import pytest

from conftest import User, error_code

NEW = "calkiem-nowe"


def change(user, old, new=NEW):
    return user.post("/api/auth/change-password", json={"old_password": old, "new_password": new})


def login(client, user, password):
    return client.post("/api/auth/login", json={"email": user.email, "password": password}).status_code


@pytest.mark.parametrize("state", ["uncreated_account", "unverified", "verified"])
def test_change_password(client, make_user, state):
    user = make_user(state)
    other_device = User(client, user.id, user.email, user.password)
    stranger = make_user()
    assert change(user, user.password).status_code == 200
    assert user.get("/api/user/class").status_code == 200
    assert other_device.get("/api/user/class").status_code == 401
    assert stranger.get("/api/user/class").status_code == 200
    assert (login(client, user, user.password), login(client, user, NEW)) == (401, 200)


def test_errors_change_nothing(client, user, make_user):
    for old, new, status, code in [
        ("zle-haslo", NEW, 400, "WRONG_PASSWORD"),
        ("x" * 100, NEW, 400, "WRONG_PASSWORD"),
        (user.password, user.password, 422, "SAME_PASSWORD"),
    ]:
        response = change(user, old, new)
        assert (response.status_code, error_code(response)) == (status, code)
    assert change(user, user.password, "krotkie").status_code == 422
    assert login(client, user, user.password) == 200

    oauth = make_user(password=None)
    response = change(oauth, "cokolwiek")
    assert (response.status_code, error_code(response)) == (409, "PASSWORD_NOT_SET")


def test_attempt_limit_is_per_user(user, make_user):
    for _ in range(5):
        assert change(user, "zle").status_code == 400
    response = change(user, user.password)
    assert (response.status_code, error_code(response)) == (429, "TOO_MANY_ATTEMPTS")
    assert int(response.headers["Retry-After"]) > 0
    other = make_user()
    assert change(other, other.password).status_code == 200
