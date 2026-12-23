import threading

import pytest

from conftest import User, error_code

URL = "/api/auth/delete-account"


def delete(user, outbox):
    assert user.post(URL).status_code == 200
    return user.post(f"{URL}/confirm", json={"code": outbox[-1].code})


@pytest.mark.parametrize("state", ["uncreated_account", "unverified", "verified"])
@pytest.mark.parametrize("password", ["haslo-testowe", None])
def test_delete_in_every_state(client, make_user, outbox, sql, state, password):
    user, other = make_user(state, password=password), make_user()
    second_device = User(client, user.id, user.email, password)
    response = delete(user, outbox)
    assert (response.status_code, response.content) == (204, b"")
    assert sql("SELECT id FROM users") == [{"id": other.id}]
    assert user.get("/api/user/class").status_code == second_device.get("/api/user/class").status_code == 401
    assert client.post("/api/auth/session_token", headers={"refresh-token": user.tokens["refresh_token"]}).status_code == 401
    assert [mail.to for mail in outbox] == [user.email] * 2
    assert make_user(email=user.email).get("/api/user/me").status_code == 200  # adres jest znowu wolny


def test_everything_disappears_with_files(make_user, outbox, sql, image, uploaded):
    leaving, other = make_user(), make_user()
    for user, name in ((leaving, "odchodzi"), (other, "zostaje")):
        sql("INSERT INTO profiles (id, username, first_name, last_name) VALUES (%s, %s, 'A', 'B')", (user.id, name))
        assert user.put("/api/user/profile/avatar", files={"image": image()}).status_code == 200
        assert user.post("/api/listing", data={"name": name, "price": "1", "category_id": "9"},
                         files=[("images", image()), ("images", image())]).status_code == 201
    sql("UPDATE listings SET verification_status = 'accepted'")
    ids = {row["user_id"]: row["id"] for row in sql("SELECT id, user_id FROM listings")}
    # Rozmowy w obu rolach, ze zdjęciami od obu osób.
    for buyer, seller in ((leaving, other), (other, leaving)):
        response = buyer.post("/api/chat/image", data={"listing_id": ids[seller.id]}, files={"image": image()})
        assert response.status_code == 201
        chat = response.json()["conversation_id"]
        assert seller.post(f"/api/chat/{chat}/messages/image", files={"image": image()}).status_code == 201
    assert other.post("/api/report", json={"conversation_id": chat, "reason": "spam"}).status_code == 201
    assert other.put(f"/api/listing/{ids[leaving.id]}/favorite").status_code == 204
    assert [len(uploaded(d)) for d in ("listings", "avatars", "chat")] == [4, 2, 4]

    assert delete(leaving, outbox).status_code == 204
    kept = sql("SELECT i.file_name AS f FROM listing_images i JOIN listings l ON l.id = i.listing_id WHERE l.user_id = %s",
               (other.id,))
    assert uploaded("listings") == {row["f"] for row in kept} and len(kept) == 2
    assert uploaded("avatars") == {row["f"] for row in sql("SELECT avatar_file_name AS f FROM profiles")}
    assert uploaded("chat") == set()
    for table in ("conversations", "messages", "message_images", "reports", "listing_favorites"):
        assert sql(f"SELECT COUNT(*) AS n FROM {table}") == [{"n": 0}], table
    assert other.get("/api/chat").json()["items"] == []


def test_wrong_code_keeps_account(user, make_user, outbox, sql):
    assert user.post(f"{URL}/confirm", json={"code": "123456"}).status_code == 400  # bez wysłanego kodu
    user.post(URL)
    code = outbox[-1].code
    stranger = make_user()
    assert stranger.post(f"{URL}/confirm", json={"code": code}).status_code == 400
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(5):
        response = user.post(f"{URL}/confirm", json={"code": wrong})
        assert (response.status_code, error_code(response)) == (400, "INVALID_CODE")
    assert user.post(f"{URL}/confirm", json={"code": code}).status_code == 400  # limit prób
    assert sql("SELECT COUNT(*) AS n FROM users") == [{"n": 2}]


def test_code_for_other_purpose_does_not_delete(client, user, outbox):
    client.post("/api/auth/reset-password", json={"email": user.email})
    assert user.post(f"{URL}/confirm", json={"code": outbox[-1].code}).status_code == 400


def test_resend_limit(user, outbox):
    assert user.post(URL).status_code == 200
    response = user.post(URL)
    assert (response.status_code, error_code(response)) == (429, "TOO_MANY_CODES")
    assert int(response.headers["Retry-After"]) > 0 and len(outbox) == 1


def test_admin_must_lose_role_first(make_user, outbox, sql):
    admin = make_user("admin")
    response = admin.post(URL)
    assert (response.status_code, error_code(response)) == (409, "ADMIN_ACCOUNT")
    # Rola nadana już po wysłaniu kodu też blokuje usunięcie.
    promoted = make_user()
    promoted.post(URL)
    sql("UPDATE users SET state = 'admin' WHERE id = %s", (promoted.id,))
    assert promoted.post(f"{URL}/confirm", json={"code": outbox[-1].code}).status_code == 409
    assert sql("SELECT COUNT(*) AS n FROM users") == [{"n": 2}]


def test_delete_while_receiving_images(make_user, make_listing, outbox, sql, image, uploaded):
    """Zdjęcie wysłane w trakcie usuwania nie może zostać na dysku bez właściciela."""
    leaving, other = make_user(), make_user()
    response = other.post("/api/chat", json={"listing_id": make_listing(leaving), "body": "Hej"})
    url = f"/api/chat/{response.json()['conversation_id']}/messages/image"
    leaving.post(URL)
    codes, photo = [], image()

    def send():
        for _ in range(8):
            codes.append(other.post(url, files={"image": photo}).status_code)

    threads = [threading.Thread(target=send) for _ in range(3)]
    for thread in threads:
        thread.start()
    assert leaving.post(f"{URL}/confirm", json={"code": outbox[-1].code}).status_code == 204
    for thread in threads:
        thread.join()
    assert set(codes) <= {201, 404} and len(codes) == 24
    assert sql("SELECT COUNT(*) AS n FROM messages") == [{"n": 0}] and uploaded("chat") == set()
