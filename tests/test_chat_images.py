import io
import uuid

from PIL import Image

from chat import conversations, images
from conftest import error_code
from test_chat import CHAT, auth, buyer, chat, listing, seller, send  # noqa: F401


def send_image(user, chat_id, data, **form):
    return user.post(f"{CHAT}/{chat_id}/messages/image", files={"image": ("a.jpg", data, "image/jpeg")}, data=form)


def test_send_and_download(buyer, seller, chat, image, uploaded):
    sent = send_image(buyer, chat, image(4000, 3000))
    assert sent.status_code == 201
    message = sent.json()
    url = f"{CHAT}/{chat}/messages/{message['id']}/image"
    assert (message["body"], message["image"]) == ("", {"url": url, "width": 1920, "height": 1440})
    for user in (buyer, seller):
        response = user.get(url)
        assert (response.status_code, response.headers["content-type"]) == (200, "image/webp")
        assert "private" in response.headers["cache-control"]
        assert Image.open(io.BytesIO(response.content)).size == (1920, 1440)
        assert user.get(f"{CHAT}/{chat}").json()["last_message"]["image"] == message["image"]
        assert user.get(f"{CHAT}/{chat}/messages").json()["items"][-1]["image"] == message["image"]
    assert seller.get(f"{CHAT}/unread").json() == {"unread_count": 2}
    assert send(seller, chat).json()["image"] is None
    assert len(uploaded("chat")) == 1


def test_caption(buyer, chat, image):
    assert send_image(buyer, chat, image(), body="  Taki rower ").json()["body"] == "Taki rower"
    assert send_image(buyer, chat, image(), body="x" * 2001).status_code == 422


def test_only_participants_can_download(client, make_user, buyer, seller, chat, image, uploaded):
    message = send_image(buyer, chat, image()).json()
    url = message["image"]["url"]
    assert client.get(url).status_code == 401
    for state in ("verified", "admin"):
        response = make_user(state).get(url)
        assert (response.status_code, error_code(response)) == (404, "IMAGE_NOT_FOUND")
    assert buyer.get(f"{CHAT}/inna/messages/{message['id']}/image").status_code == 404
    assert buyer.get(f"{CHAT}/{chat}/messages/{message['id'] - 1}/image").status_code == 404  # bez zdjęcia
    [name] = uploaded("chat")
    for path in (f"/media/chat/{name}", f"/media/listings/../chat/{name}", f"/media/listings/..%2fchat%2f{name}"):
        assert client.get(path).status_code == 404


def test_missing_file(buyer, chat, image):
    url = send_image(buyer, chat, image()).json()["image"]["url"]
    for path in images.CHAT_IMAGES_DIR.iterdir():
        path.unlink()
    assert error_code(buyer.get(url)) == "IMAGE_NOT_FOUND"


def test_retry_keeps_one_file(buyer, chat, image, uploaded):
    client_id = str(uuid.uuid4())
    first = send_image(buyer, chat, image(), client_id=client_id)
    assert send_image(buyer, chat, image(), client_id=client_id).json() == first.json()
    assert len(uploaded("chat")) == 1


def test_start_with_image(buyer, seller, listing, image, uploaded):
    def start(**form):
        return buyer.post(f"{CHAT}/image", files={"image": ("a.png", image(fmt="PNG"), "image/png")}, data=form)

    first = start(listing_id=listing, body="Czy to ten?")
    assert first.status_code == 201 and first.json()["image"]["width"] == 40
    assert start(listing_id=listing).json()["conversation_id"] == first.json()["conversation_id"]
    assert error_code(start(listing_id="brak")) == "LISTING_NOT_FOUND"
    assert len(uploaded("chat")) == 2


def test_failures_leave_no_files(make_user, buyer, seller, chat, image, uploaded):
    response = send_image(buyer, chat, b"to nie jest zdjecie")
    assert (response.status_code, error_code(response)) == (422, "INVALID_IMAGE")
    assert buyer.post(f"{CHAT}/{chat}/messages/image", data={"body": "x"}).status_code == 422
    assert error_code(send_image(make_user(), chat, image())) == "CONVERSATION_NOT_FOUND"
    seller.put(f"/api/user/{buyer.id}/block")
    assert error_code(send_image(buyer, chat, image())) == "RECIPIENT_UNAVAILABLE"
    assert uploaded("chat") == set()


def test_image_limit(buyer, chat, image, monkeypatch):
    monkeypatch.setattr(conversations._image_limiter, "limit", 1)
    assert send_image(buyer, chat, image()).status_code == 201
    response = send_image(buyer, chat, image())
    assert (response.status_code, error_code(response)) == (429, "TOO_MANY_MESSAGES")
    assert send(buyer, chat).status_code == 201


def test_live_event(client, buyer, seller, chat, image):
    with client.websocket_connect(f"{CHAT}/ws") as ws:
        auth(ws, seller)
        sent = send_image(buyer, chat, image()).json()
        assert ws.receive_json()["message"] == {**sent, "is_mine": False}


def test_admin_sees_only_reported_images(make_user, buyer, seller, chat, image):
    before = send_image(buyer, chat, image()).json()["id"]
    report = seller.post("/api/report", json={"conversation_id": chat, "reason": "inappropriate"}).json()["id"]
    after = send_image(buyer, chat, image()).json()["id"]
    admin, url = make_user("admin"), f"/api/admin/reports/{report}/messages"
    text, photo = admin.get(url).json()["items"]
    assert text["image"] is None and photo["image"]["url"] == f"{url}/{before}/image"
    assert admin.get(photo["image"]["url"]).headers["content-type"] == "image/webp"
    assert error_code(admin.get(f"{url}/{after}/image")) == "IMAGE_NOT_FOUND"
    assert seller.get(photo["image"]["url"]).status_code == 403
