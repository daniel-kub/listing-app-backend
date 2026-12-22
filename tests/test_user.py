import io
from concurrent.futures import ThreadPoolExecutor

import pytest
from PIL import Image

from conftest import AUTO_VERIFY_DOMAIN, error_code

AVATAR = "/api/user/profile/avatar"


def profile(user, username="jan.nowak", **changes):
    body = {"username": username, "first_name": "Jan", "last_name": "Żółć", "class_id": 1, **changes}
    return user.post("/api/user/profile", json=body)


def put_avatar(user, data):
    return user.put(AVATAR, files={"image": ("a.jpg", data)})


def test_classes(user):
    classes = user.get("/api/user/class").json()
    assert len(classes) == 17 and {"id", "name"} == classes[0].keys()


@pytest.mark.parametrize("email, state", [
    ("jan@example.com", "unverified"),
    (f"jan@{AUTO_VERIFY_DOMAIN}", "verified"),
    (f"jan@zla-{AUTO_VERIFY_DOMAIN}", "unverified"),
    (f"jan@{AUTO_VERIFY_DOMAIN}.evil.com", "unverified"),
])
def test_create_profile(make_user, sql, email, state):
    user = make_user("uncreated_account", email=email)
    response = profile(user)
    assert (response.status_code, response.json()["state"]) == (201, state)
    assert sql("SELECT state FROM users") == [{"state": state}]
    response = profile(user, "inny")
    assert (response.status_code, error_code(response)) == (409, "PROFILE_EXISTS")


def test_username_is_unique_ignoring_case(make_user, sql):
    assert profile(make_user("uncreated_account"), "Jan").status_code == 201
    second = make_user("uncreated_account")
    response = profile(second, "jan")
    assert (response.status_code, error_code(response)) == (409, "USERNAME_TAKEN")
    assert sql("SELECT state FROM users WHERE id = %s", (second.id,)) == [{"state": "uncreated_account"}]
    assert profile(second, "jan2").status_code == 201


@pytest.mark.parametrize("changes", [
    {"username": "ab"}, {"username": "ze spacja"}, {"username": "x" * 51}, {"username": "<b>jan</b>"},
    {"first_name": "   "}, {"last_name": "x" * 101}, {"class_id": 0}, {"class_id": 9999},
])
def test_invalid_profile(make_user, sql, changes):
    assert profile(make_user("uncreated_account"), **changes).status_code == 422
    assert sql("SELECT id FROM profiles") == []


def test_parallel_profile_creation(make_user):
    user = make_user("uncreated_account")
    with ThreadPoolExecutor(4) as pool:
        codes = sorted(pool.map(lambda i: profile(user, f"jan{i}").status_code, range(4)))
    assert codes == [201, 409, 409, 409]


def test_me_returns_profile(make_user, sql):
    user = make_user("uncreated_account", email=f"jan@{AUTO_VERIFY_DOMAIN}")
    profile(user)
    [school_class] = sql("SELECT name FROM classes WHERE id = 1")
    expected = {
        "id": user.id, "email": user.email, "username": "jan.nowak", "first_name": "Jan", "last_name": "Żółć",
        "class_name": school_class["name"], "avatar_url": None,
    }
    assert user.get("/api/user/me").json() == expected
    # Usunięcie klasy zeruje class_id, ale profil ma być nadal widoczny.
    sql("UPDATE profiles SET class_id = NULL WHERE id = %s", (user.id,))
    assert user.get("/api/user/me").json() == {**expected, "class_name": None}


def test_me_without_profile(user):
    me = user.get("/api/user/me").json()
    assert me["email"] == user.email
    assert [me[key] for key in ("username", "first_name", "last_name", "class_name", "avatar_url")] == [None] * 5


def test_public_profile_hides_private_data(user, make_user, sql):
    other = make_user()
    response = user.get(f"/api/user/{other.id}")
    assert response.json().keys() == {"id", "created_at", "username", "class_name", "avatar_url", "is_blocked"}
    sql("UPDATE users SET is_banned = 1 WHERE id = %s", (other.id,))
    assert user.get(f"/api/user/{other.id}").status_code == 404
    assert user.get("/api/user/nieznany").status_code == 404


def test_avatar(client, make_user, image, uploaded):
    user = make_user("uncreated_account", email=f"jan@{AUTO_VERIFY_DOMAIN}")
    response = put_avatar(user, image())
    assert (response.status_code, error_code(response)) == (404, "PROFILE_NOT_FOUND")
    assert uploaded("avatars") == set()

    profile(user)
    assert user.get("/api/user/me").json()["avatar_url"] is None
    first = put_avatar(user, image(2000, 1000)).json()["avatar_url"]
    assert Image.open(io.BytesIO(client.get(first).content)).size == (512, 256)
    assert user.get("/api/user/me").json()["avatar_url"] == first
    assert user.get(f"/api/user/{user.id}").json()["avatar_url"] == first

    second = put_avatar(user, image()).json()["avatar_url"]
    assert client.get(first).status_code == 404 and len(uploaded("avatars")) == 1
    response = put_avatar(user, b"to nie zdjecie")
    assert (response.status_code, error_code(response)) == (422, "INVALID_IMAGE")
    assert client.get(second).status_code == 200

    assert user.delete(AVATAR).status_code == 204
    assert user.delete(AVATAR).status_code == 204
    assert uploaded("avatars") == set()
    assert user.get("/api/user/me").json()["avatar_url"] is None
