import pytest

from conftest import error_code
from test_app import PUBLIC, endpoints
from verification import cron
from verification.jev import Verdict

USERS = "/api/admin/users"
LISTINGS = "/api/admin/listings"
NEW_USER = {"email": "nowy@example.com", "username": "nowy", "first_name": "Łukasz", "last_name": "Żółć", "class_id": 1}


@pytest.fixture
def admin(make_user):
    return make_user("admin")


@pytest.fixture
def add_profile(sql):
    def add(user, username="jan"):
        sql("INSERT INTO profiles (id, username, first_name, last_name) VALUES (%s, %s, 'Jan', 'Nowak')",
            (user.id, username))
        return user
    return add


def admin_login(client, email, password):
    return client.post("/api/admin/login", json={"email": email, "password": password})


def verdict(admin, listing_id, status, **extra):
    updated_at = admin.get(f"{LISTINGS}/{listing_id}").json()["updated_at"]
    return admin.put(f"{LISTINGS}/{listing_id}/verdict", json={"status": status, "updated_at": updated_at, **extra})


# --- dostęp ---

def test_login(client, admin):
    response = admin_login(client, admin.email, admin.password)
    assert response.status_code == 200
    headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
    assert client.get("/api/admin/stats", headers=headers).status_code == 200


def test_login_rejects_non_admins(client, user, admin, sql):
    before = sql("SELECT COUNT(*) AS n FROM sessions")
    response = admin_login(client, user.email, user.password)
    assert (response.status_code, error_code(response)) == (403, "NOT_ADMIN")
    # Bez poprawnego hasła nie widać, czy konto jest adminem.
    wrong = [admin_login(client, email, "zle-haslo") for email in (user.email, admin.email, "brak@example.com")]
    assert {(r.status_code, r.text) for r in wrong} == {(401, wrong[0].text)}
    sql("UPDATE users SET is_banned = 1 WHERE id = %s", (admin.id,))
    assert admin_login(client, admin.email, admin.password).status_code == 403
    assert sql("SELECT COUNT(*) AS n FROM sessions") == before


def test_every_endpoint_requires_admin(client, user):
    checked = [(m, p) for m, p in endpoints(client) if p.startswith("/api/admin/") and p not in PUBLIC]
    assert len(checked) >= 12
    for method, path in checked:
        response = user.request(method, path.replace("{", "").replace("}", ""))
        assert (response.status_code, error_code(response)) == (403, "NOT_ADMIN"), (method, path)


# --- użytkownicy ---

def test_created_user_sets_own_password(client, admin, outbox):
    response = admin.post(USERS, json=NEW_USER)
    assert response.status_code == 201
    created = response.json()
    assert (created["state"], created["is_active"], created["class_name"]) == ("verified", False, "1A")
    assert [mail.to for mail in outbox] == [NEW_USER["email"]]
    assert "reset hasła" in outbox[0].text and "reset hasła" in outbox[0].html

    client.post("/api/auth/reset-password", json={"email": NEW_USER["email"]})
    assert client.post("/api/auth/reset-password/verify", json={
        "email": NEW_USER["email"], "code": outbox[1].code, "new_password": "moje-haslo-1"}).status_code == 200
    login = client.post("/api/auth/login", json={"email": NEW_USER["email"], "password": "moje-haslo-1"})
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert client.get("/api/user/me", headers=headers).json()["username"] == "nowy"


@pytest.mark.parametrize("changes, status, code", [
    ({"username": "inny"}, 409, "EMAIL_TAKEN"),
    ({"email": "inny@example.com", "username": "NOWY"}, 409, "USERNAME_TAKEN"),
    ({"email": "inny@example.com", "username": "inny", "class_id": 9999}, 422, "CLASS_NOT_FOUND"),
])
def test_create_user_conflicts(admin, sql, outbox, changes, status, code):
    assert admin.post(USERS, json=NEW_USER).status_code == 201
    response = admin.post(USERS, json={**NEW_USER, **changes})
    assert (response.status_code, error_code(response)) == (status, code)
    assert sql("SELECT COUNT(*) AS n FROM users") == [{"n": 2}]  # admin + pierwszy, bez śladu po nieudanym
    assert len(outbox) == 1


def test_verify_user(admin, make_user, add_profile):
    user = add_profile(make_user("unverified"))
    url = f"{USERS}/{user.id}/state"
    assert user.get("/api/user/me").status_code == 403
    assert admin.put(url, json={"state": "verified"}).json()["state"] == "verified"
    assert user.get("/api/user/me").status_code == 200
    assert admin.put(url, json={"state": "admin"}).status_code == 200
    assert user.get("/api/admin/stats").status_code == 200
    assert admin.put(url, json={"state": "unverified"}).status_code == 200
    assert user.get("/api/admin/stats").status_code == 403  # od razu, ten sam token
    assert admin.put(url, json={"state": "uncreated_account"}).status_code == 422


def test_cannot_verify_without_profile(admin, make_user, sql):
    user = make_user("uncreated_account")
    response = admin.put(f"{USERS}/{user.id}/state", json={"state": "verified"})
    assert (response.status_code, error_code(response)) == (409, "PROFILE_NOT_CREATED")
    assert sql("SELECT state FROM users WHERE id = %s", (user.id,)) == [{"state": "uncreated_account"}]


def test_ban_and_unban(client, admin, user):
    url = f"{USERS}/{user.id}/ban"
    assert admin.put(url).status_code == 204
    assert user.get("/api/user/me").status_code == 401
    assert admin.get(f"{USERS}/{user.id}").json()["is_banned"] is True
    assert admin.delete(url).status_code == 204
    assert user.get("/api/user/me").status_code == 401  # stara sesja nie ożywa
    login = client.post("/api/auth/login", json={"email": user.email, "password": user.password})
    assert login.status_code == 200


def test_logout_user(admin, user):
    assert admin.get(f"{USERS}/{user.id}").json()["active_sessions"] == 1
    assert admin.delete(f"{USERS}/{user.id}/sessions").status_code == 204
    assert user.get("/api/user/me").status_code == 401


def test_admin_cannot_lock_himself_out(admin, add_profile):
    add_profile(admin)
    for response in (admin.put(f"{USERS}/{admin.id}/ban"),
                     admin.put(f"{USERS}/{admin.id}/state", json={"state": "verified"})):
        assert (response.status_code, error_code(response)) == (409, "CANNOT_MODIFY_SELF")
    assert admin.get("/api/admin/stats").status_code == 200


def test_list_users(admin, make_user, add_profile, sql):
    waiting = add_profile(make_user("unverified"), "czeka_1")
    banned = add_profile(make_user(), "zly")
    sql("UPDATE users SET is_banned = 1 WHERE id = %s", (banned.id,))
    sql("UPDATE profiles SET first_name = 'Łukasz' WHERE id = %s", (waiting.id,))

    def ids(**params):
        return [item["id"] for item in admin.get(USERS, params=params).json()["items"]]

    assert set(ids()) == {admin.id, waiting.id, banned.id}
    assert ids(state="unverified") == ids(q="lukasz nowak") == ids(q="czeka_1") == [waiting.id]
    assert ids(banned=True) == [banned.id]
    assert ids(q="%") == []
    first = admin.get(USERS, params={"limit": 2}).json()
    assert first["next_offset"] == 2
    assert len(admin.get(USERS, params={"limit": 2, "offset": 2}).json()["items"]) == 1
    assert not {"password_hash"} & first["items"][0].keys()


def test_missing_user(admin):
    for method, path, body in (("GET", "", None), ("PUT", "/state", {"state": "verified"}), ("PUT", "/ban", None),
                               ("DELETE", "/ban", None), ("DELETE", "/sessions", None)):
        response = admin.request(method, f"{USERS}/brak{path}", json=body)
        assert (response.status_code, error_code(response)) == (404, "USER_NOT_FOUND")


# --- ogłoszenia ---

@pytest.mark.parametrize("current", ["pending", "processing", "accepted", "rejected"])
def test_verdict_in_every_status(admin, user, make_user, make_listing, current):
    viewer = make_user()
    listing_id = make_listing(user, status=current)
    response = verdict(admin, listing_id, "rejected", note="Spam")
    assert (response.status_code, response.json()["status"], response.json()["verification_note"]) == (
        200, "rejected", "Spam")
    assert viewer.get(f"/api/listing/{listing_id}").status_code == 404
    response = verdict(admin, listing_id, "accepted")
    assert (response.json()["status"], response.json()["verification_note"]) == ("accepted", None)
    assert viewer.get(f"/api/listing/{listing_id}").status_code == 200


def test_rejection_needs_reason(admin, user, make_listing):
    listing_id = make_listing(user)
    assert verdict(admin, listing_id, "rejected").status_code == 422
    assert verdict(admin, listing_id, "rejected", note="  ").status_code == 422


def test_verdict_on_changed_listing(admin, user, make_listing, sql):
    listing_id = make_listing(user)
    seen = admin.get(f"{LISTINGS}/{listing_id}").json()["updated_at"]
    assert user.patch(f"/api/listing/{listing_id}", json={"name": "Podmienione"}).status_code == 200
    response = admin.put(f"{LISTINGS}/{listing_id}/verdict", json={"status": "accepted", "updated_at": seen})
    assert (response.status_code, error_code(response)) == (409, "LISTING_CHANGED")
    assert sql("SELECT verification_status AS s FROM listings") == [{"s": "pending"}]


def test_admin_verdict_wins_with_jev(admin, user, make_listing, monkeypatch, sql):
    listing_id = make_listing(user, status="pending")

    def verify(listing):
        assert verdict(admin, listing_id, "rejected", note="Nie").status_code == 200
        return Verdict(True)

    monkeypatch.setattr(cron, "verify_listing", verify)
    cron.run()
    assert sql("SELECT verification_status AS s, verification_note AS n FROM listings") == [{"s": "rejected", "n": "Nie"}]


def test_list_and_details(admin, user, make_user, make_listing):
    other = make_user()
    old = make_listing(user, "Żółty rower", status="pending", filters={1: "nowy"}, description="opis")
    new = make_listing(other, "Książka", status="rejected")

    def ids(**params):
        return [item["id"] for item in admin.get(LISTINGS, params=params).json()["items"]]

    assert ids() == [new, old] and ids(sort="oldest") == [old, new]
    assert ids(status="pending") == ids(user_id=user.id) == ids(q="zolty") == [old]
    assert admin.get(LISTINGS, params={"limit": 1}).json()["next_offset"] == 1
    assert admin.get(LISTINGS, params={"status": "zly"}).status_code == 422
    details = admin.get(f"{LISTINGS}/{old}").json()
    assert details["author"] == {"id": user.id, "email": user.email, "username": None, "is_banned": False}
    assert (details["description"], details["category_name"]) == ("opis", "Lektury")
    assert details["filters"] == [{"filter_id": 1, "name": "Stan", "value": "nowy"}]


def test_delete_listing_with_files(admin, user, image, uploaded, sql):
    created = user.post("/api/listing", data={"name": "Rower", "price": "10", "category_id": "9"},
                        files=[("images", ("a.jpg", image()))])
    assert created.status_code == 201 and len(uploaded("listings")) == 1
    url = f"{LISTINGS}/{created.json()['id']}"
    assert len(admin.get(url).json()["images"]) == 1
    assert admin.delete(url).status_code == 204
    assert uploaded("listings") == set() and sql("SELECT id FROM listings") == []
    for response in (admin.get(url), admin.delete(url),
                     admin.put(f"{url}/verdict", json={"status": "accepted", "updated_at": "2026-01-01T00:00:00"})):
        assert (response.status_code, error_code(response)) == (404, "LISTING_NOT_FOUND")


def test_stats(admin, user, make_listing):
    make_listing(user, status="pending")
    assert admin.get("/api/admin/stats").json() == {
        "users": {"uncreated_account": 0, "unverified": 0, "verified": 1, "admin": 1},
        "banned_users": 0,
        "open_reports": 0,
        "listings": {"pending": 1, "processing": 0, "accepted": 0, "rejected": 0},
    }
