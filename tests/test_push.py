import json

import pytest

import config
from auth.session import create_session
from push import fcm
from test_chat import buyer, chat, listing, seller, send  # noqa: F401
from test_chat_images import send_image

TOKEN = "/api/user/push-token"


class Inline:
    """Zamiast puli wątków: wysyła od razu."""
    def submit(self, function, *args):
        function(*args)


@pytest.fixture
def sent(monkeypatch):
    """Ładunki, które poszłyby do FCM."""
    payloads = []
    monkeypatch.setattr(config, "FCM_SERVICE_ACCOUNT", {"project_id": "test"})
    monkeypatch.setattr(fcm, "_executor", Inline())
    monkeypatch.setattr(fcm, "_send", lambda payload: payloads.append(payload["message"]) or True)
    return payloads


def register(user, token):
    response = user.put(TOKEN, json={"token": token})
    assert response.status_code == 204


def test_recipient_is_notified(buyer, seller, chat, sql, sent):
    register(buyer, "tel-kupujacego")
    register(seller, "tel-autora")
    sql("INSERT INTO profiles (id, username, first_name, last_name, class_id) "
        "SELECT %s, 'jan', 'Jan', 'K', MIN(id) FROM classes", (buyer.id,))
    message = send(buyer, chat, "Czy\n aktualne?").json()
    [push] = sent
    assert push["token"] == "tel-autora"
    assert push["notification"] == {"title": "jan", "body": "Czy aktualne?"}
    assert push["data"] == {
        "type": "message", "conversation_id": chat, "message_id": str(message["id"]), "tag": chat}
    assert push["android"]["notification"] == {"channel_id": "messages", "tag": chat}
    send(seller, chat, "Tak")
    assert (sent[1]["token"], sent[1]["notification"]["title"]) == ("tel-kupujacego", "Użytkownik")


def test_preview(buyer, seller, chat, image, sent):
    register(seller, "tel")
    send(buyer, chat, "🚲" * 2000)
    send_image(buyer, chat, image())
    send_image(buyer, chat, image(), body="Rama")
    long, photo, caption = (push["notification"]["body"] for push in sent)
    assert len(long) == 200 and long.endswith("…")
    assert (photo, caption) == ("Zdjęcie", "Zdjęcie: Rama")
    assert all(len(json.dumps(push, ensure_ascii=False).encode()) < 4000 for push in sent)


def test_retry_is_not_notified_twice(buyer, seller, chat, sent):
    register(seller, "tel")
    client_id = "7d9f1f0e-52a4-4e55-9b0d-0f1f5a1b2c3d"
    send(buyer, chat, client_id=client_id)
    send(buyer, chat, client_id=client_id)
    assert len(sent) == 1


@pytest.mark.parametrize("change", [
    "UPDATE sessions SET revoked_at = UTC_TIMESTAMP(3) WHERE user_id = %s",
    "UPDATE sessions SET expires_at = UTC_TIMESTAMP(3) - INTERVAL 1 DAY WHERE user_id = %s",
    "UPDATE users SET state = 'unverified' WHERE id = %s",
])
def test_no_push_without_access(buyer, seller, chat, sql, sent, change):
    register(seller, "tel")
    sql(change, (seller.id,))
    assert send(buyer, chat).status_code == 201
    assert sent == []


def test_token_moves_between_accounts(buyer, seller, chat, sql, sent):
    register(seller, "stary")
    register(seller, "tel")
    register(buyer, "tel")  # inne konto na tym samym telefonie
    assert sql("SELECT token FROM push_tokens") == [{"token": "tel"}]
    send(buyer, chat)
    assert sent == []


def test_every_device_and_unregister(client, buyer, seller, chat, sql, sent):
    register(seller, "tel-1")
    other = create_session(seller.id, "pytest", "127.0.0.1")["access_token"]
    client.put(TOKEN, json={"token": "tel-2"}, headers={"Authorization": f"Bearer {other}"})
    send(buyer, chat)
    assert {push["token"] for push in sent} == {"tel-1", "tel-2"}
    assert seller.delete(TOKEN).status_code == seller.delete(TOKEN).status_code == 204
    assert sql("SELECT token FROM push_tokens") == [{"token": "tel-2"}]


@pytest.mark.parametrize("token", ["", "a b", "ą", "x" * 513, None])
def test_invalid_token(user, token):
    assert user.put(TOKEN, json={"token": token}).status_code == 422


def test_push_failure_does_not_break_chat(buyer, seller, chat, sql, sent, monkeypatch):
    register(seller, "tel")

    def fail(payload):
        raise OSError("brak sieci")
    monkeypatch.setattr(fcm, "_send", fail)
    assert send(buyer, chat).status_code == 201
    assert len(sql("SELECT token FROM push_tokens")) == 1


@pytest.mark.parametrize("status, body, kept", [
    (200, {}, True),
    (404, {"error": {"details": [{"errorCode": "UNREGISTERED"}]}}, False),
    (404, {"error": {"status": "NOT_FOUND"}}, True),  # np. zły projekt: tokeny są dobre
    (503, None, True),
])
def test_fcm_response(seller, buyer, chat, sql, monkeypatch, status, body, kept):
    requests = []

    class Response:
        status_code, ok = status, status < 400

        def json(self):
            if body is None:
                raise ValueError
            return body

    class Session:
        def __init__(self, credentials):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def post(self, url, **kwargs):
            requests.append((url, kwargs["timeout"]))
            return Response()

    monkeypatch.setattr(config, "FCM_SERVICE_ACCOUNT", {"project_id": "projekt"})
    monkeypatch.setattr(fcm, "_executor", Inline())
    monkeypatch.setattr(fcm, "_credentials", lambda: None)
    monkeypatch.setattr(fcm, "AuthorizedSession", Session)
    register(seller, "tel")
    send(buyer, chat)
    assert requests == [("https://fcm.googleapis.com/v1/projects/projekt/messages:send", fcm.TIMEOUT_SECONDS)]
    assert bool(sql("SELECT token FROM push_tokens")) is kept


def test_disabled_without_config(buyer, seller, chat, monkeypatch):
    monkeypatch.setattr(fcm, "_executor", None)
    register(seller, "tel")
    assert send(buyer, chat).status_code == 201


def test_service_account_config(monkeypatch):
    monkeypatch.setenv("FCM_SERVICE_ACCOUNT", "")
    assert config._service_account("FCM_SERVICE_ACCOUNT") is None
    account = {"project_id": "p", "client_email": "e", "private_key": "tajne", "token_uri": "u"}
    monkeypatch.setenv("FCM_SERVICE_ACCOUNT", json.dumps(account))
    assert config._service_account("FCM_SERVICE_ACCOUNT") == account
    for wrong in ("/sciezka/klucz.json", "[]", '{"private_key": "tajne"}'):
        monkeypatch.setenv("FCM_SERVICE_ACCOUNT", wrong)
        with pytest.raises(RuntimeError) as info:
            config._service_account("FCM_SERVICE_ACCOUNT")
        assert "tajne" not in str(info.value)
