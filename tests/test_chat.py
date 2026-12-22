import json
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from starlette.websockets import WebSocketDisconnect

from chat import conversations, hub
from conftest import error_code

CHAT = "/api/chat"
WS = "/api/chat/ws"


@pytest.fixture
def seller(make_user):
    return make_user()


@pytest.fixture
def buyer(make_user):
    return make_user()


@pytest.fixture
def listing(seller, make_listing):
    return make_listing(seller, "Rower")


@pytest.fixture
def chat(buyer, listing):
    """Id rozmowy z jedną wiadomością od kupującego."""
    response = start(buyer, listing)
    assert response.status_code == 201
    return response.json()["conversation_id"]


def start(user, listing_id, body="Dzień dobry", **extra):
    return user.post(CHAT, json={"listing_id": listing_id, "body": body, **extra})


def send(user, chat_id, body="Cześć", **extra):
    return user.post(f"{CHAT}/{chat_id}/messages", json={"body": body, **extra})


def bodies(user, chat_id, **params):
    page = user.get(f"{CHAT}/{chat_id}/messages", params=params).json()
    return [message["body"] for message in page["items"]], page["has_more"]


def auth(ws, user):
    ws.send_json({"type": "auth", "token": user.tokens["access_token"]})
    assert ws.receive_json() == {"type": "ready"}


def close_code(ws):
    with pytest.raises(WebSocketDisconnect) as info:
        ws.receive_text()
    return info.value.code


# --- REST ---

def test_conversation_from_both_sides(buyer, seller, listing, chat, sql):
    assert send(seller, chat, "Aktualne").status_code == 201
    [mine] = buyer.get(CHAT).json()["items"]
    [theirs] = seller.get(CHAT).json()["items"]
    assert mine["id"] == theirs["id"] == chat
    assert (mine["role"], theirs["role"]) == ("buyer", "seller")
    assert (mine["other_user"]["id"], theirs["other_user"]["id"]) == (seller.id, buyer.id)
    assert (mine["last_message"]["body"], mine["last_message"]["is_mine"], theirs["last_message"]["is_mine"]) == (
        "Aktualne", False, True)
    assert mine["listing"] == {"id": listing, "name": "Rower", "price": 10.0, "main_image": None, "is_available": True}
    assert buyer.get(f"{CHAT}/{chat}").json() == mine
    assert "email" not in json.dumps(mine)


def test_second_start_reuses_conversation(buyer, seller, listing, chat, make_listing):
    assert start(buyer, listing, "Jeszcze jedno").json()["conversation_id"] == chat
    assert bodies(buyer, chat) == (["Dzień dobry", "Jeszcze jedno"], False)
    other = start(buyer, make_listing(seller, "Książka")).json()["conversation_id"]
    assert [c["id"] for c in buyer.get(CHAT).json()["items"]] == [other, chat]
    assert [c["id"] for c in buyer.get(CHAT, params={"listing_id": listing}).json()["items"]] == [chat]
    page = buyer.get(CHAT, params={"limit": 1}).json()
    assert (len(page["items"]), page["next_offset"]) == (1, 1)


def test_who_can_start(buyer, seller, listing, make_listing, sql):
    response = start(seller, listing)
    assert (response.status_code, error_code(response)) == (409, "OWN_LISTING")
    for listing_id in ("brak", make_listing(seller, status="pending"), make_listing(seller, status="rejected")):
        response = start(buyer, listing_id)
        assert (response.status_code, error_code(response)) == (404, "LISTING_NOT_FOUND")
    sql("UPDATE users SET is_banned = 1 WHERE id = %s", (seller.id,))
    assert start(buyer, listing).status_code == 404
    assert sql("SELECT id FROM conversations") == []


def test_strangers_see_nothing(make_user, chat):
    stranger = make_user("admin")  # admin też nie czyta cudzych rozmów
    assert stranger.get(CHAT).json()["items"] == []
    for response in (stranger.get(f"{CHAT}/{chat}"), stranger.get(f"{CHAT}/{chat}/messages"), send(stranger, chat),
                     stranger.put(f"{CHAT}/{chat}/read", json={"message_id": 1})):
        assert (response.status_code, error_code(response)) == (404, "CONVERSATION_NOT_FOUND")


@pytest.mark.parametrize("body", ["", "   ", "x" * 2001, None])
def test_invalid_body(buyer, chat, body):
    assert send(buyer, chat, body).status_code == 422


def test_body_is_kept_exactly(buyer, seller, chat):
    text = "Zażółć 🚲 <b>x</b>\n'; DROP TABLE messages; --"
    assert send(buyer, chat, text).json()["body"] == text
    assert bodies(seller, chat)[0][-1] == text


def test_retry_with_client_id(buyer, seller, listing, chat):
    client_id = str(uuid.uuid4())
    first, again = send(buyer, chat, client_id=client_id), send(buyer, chat, client_id=client_id)
    assert first.json() == again.json() and first.json()["client_id"] == client_id
    assert start(buyer, listing, client_id=client_id).json()["id"] == first.json()["id"]
    assert send(seller, chat, client_id=client_id).json()["id"] != first.json()["id"]
    assert len(bodies(buyer, chat)[0]) == 3


def test_paging(buyer, chat):
    ids = [send(buyer, chat, str(n)).json()["id"] for n in range(5)]
    assert bodies(buyer, chat, limit=2) == (["3", "4"], True)
    assert bodies(buyer, chat, limit=2, before=ids[3]) == (["1", "2"], True)
    assert bodies(buyer, chat, before=ids[1]) == (["Dzień dobry", "0"], False)
    assert bodies(buyer, chat, limit=2, after=ids[1]) == (["2", "3"], True)
    assert bodies(buyer, chat, after=ids[4]) == ([], False)
    assert buyer.get(f"{CHAT}/{chat}/messages", params={"before": 1, "after": 1}).status_code == 422


def test_unread_and_read(buyer, seller, chat):
    last = send(buyer, chat).json()["id"]
    unread = lambda user: user.get(f"{CHAT}/unread").json()["unread_count"]
    assert (unread(seller), unread(buyer)) == (2, 0)
    read = lambda message_id: seller.put(f"{CHAT}/{chat}/read", json={"message_id": message_id}).status_code
    assert read(last - 1) == 204 and unread(seller) == 1
    assert read(last + 1000) == 204 and unread(seller) == 0
    assert read(last - 1) == 204 and unread(seller) == 0  # nie cofa się
    assert buyer.get(f"{CHAT}/{chat}").json()["other_last_read_id"] == last
    send(buyer, chat)
    assert unread(seller) == seller.get(f"{CHAT}/{chat}").json()["unread_count"] == 1


def test_listing_disappears(buyer, seller, listing, chat, sql):
    sql("UPDATE listings SET verification_status = 'rejected', name = 'Zakazane'")
    hidden = {"id": None, "name": "Rower", "price": None, "main_image": None, "is_available": False}
    assert buyer.get(f"{CHAT}/{chat}").json()["listing"] == hidden
    assert seller.get(f"{CHAT}/{chat}").json()["listing"]["name"] == "Zakazane"
    assert seller.delete(f"/api/listing/{listing}").status_code == 204
    for user in (buyer, seller):
        assert user.get(f"{CHAT}/{chat}").json()["listing"] == hidden
        assert send(user, chat).status_code == 201


def test_banned_recipient(buyer, seller, chat, sql):
    sql("UPDATE users SET is_banned = 1 WHERE id = %s", (seller.id,))
    assert buyer.get(f"{CHAT}/{chat}").json()["can_send"] is False
    response = send(buyer, chat)
    assert (response.status_code, error_code(response)) == (409, "RECIPIENT_UNAVAILABLE")


def test_limits(buyer, seller, chat, make_listing, monkeypatch):
    monkeypatch.setattr(conversations._conversation_limiter, "limit", 1)
    response = start(buyer, make_listing(seller))
    assert (response.status_code, error_code(response)) == (429, "TOO_MANY_MESSAGES")
    monkeypatch.setattr(conversations._message_limiter, "limit", 2)
    assert send(buyer, chat).status_code == 201
    response = send(buyer, chat)
    assert response.status_code == 429 and int(response.headers["Retry-After"]) > 0
    assert send(seller, chat).status_code == 201


def test_parallel_start_and_send(buyer, seller, listing, sql):
    with ThreadPoolExecutor(8) as pool:
        answers = list(pool.map(lambda n: start(buyer, listing, str(n)), range(8)))
    assert [r.status_code for r in answers] == [201] * 8
    [row] = sql("SELECT id, last_message_id AS last FROM conversations")
    with ThreadPoolExecutor(8) as pool:
        answers = list(pool.map(lambda n: send((buyer, seller)[n % 2], row["id"], str(n)), range(16)))
    assert [r.status_code for r in answers] == [201] * 16
    [row] = sql("SELECT last_message_id AS last FROM conversations")
    assert sql("SELECT MAX(id) AS last, COUNT(*) AS n FROM messages") == [{"last": row["last"], "n": 24}]


# --- WebSocket ---

def test_live_messages_and_read(client, buyer, seller, chat):
    with client.websocket_connect(WS) as first, client.websocket_connect(WS) as second:
        auth(first, buyer)
        auth(second, seller)
        sent = send(seller, chat, "Na żywo").json()
        got = first.receive_json()
        assert got == {"type": "message", "message": {**sent, "is_mine": False}}
        assert second.receive_json() == {"type": "message", "message": sent}  # inne urządzenia nadawcy
        buyer.put(f"{CHAT}/{chat}/read", json={"message_id": sent["id"]})
        event = {"type": "read", "conversation_id": chat, "last_read_id": sent["id"]}
        assert first.receive_json() == {**event, "by_me": True}
        assert second.receive_json() == {**event, "by_me": False}
        first.send_text('{"type":"ping"}')
        assert first.receive_json() == {"type": "pong"}


def test_stranger_gets_no_events(client, make_user, buyer, chat):
    with client.websocket_connect(WS) as ws:
        auth(ws, make_user())
        send(buyer, chat)
        ws.send_text('{"type":"ping"}')
        assert ws.receive_json() == {"type": "pong"}


def test_retry_is_not_published_twice(client, buyer, seller, chat):
    client_id = str(uuid.uuid4())
    with client.websocket_connect(WS) as ws:
        auth(ws, seller)
        for body in ("raz", "raz"):
            send(buyer, chat, body, client_id=client_id)
        send(buyer, chat, "dwa")
        assert [ws.receive_json()["message"]["body"] for _ in range(2)] == ["raz", "dwa"]


@pytest.mark.parametrize("frame", ["x", "[]", "1", "{}", '{"type":"auth"}', '{"type":"auth","token":5}',
                                   '{"type":"auth","token":"zly"}'])
def test_socket_requires_token(client, frame):
    with client.websocket_connect(WS) as ws:
        ws.send_text(frame)
        assert close_code(ws) == hub.CLOSE_UNAUTHORIZED


def test_socket_auth_timeout(client, monkeypatch):
    monkeypatch.setattr(hub, "AUTH_TIMEOUT_SECONDS", 0.05)
    with client.websocket_connect(WS) as ws:
        assert close_code(ws) == hub.CLOSE_UNAUTHORIZED


def test_socket_requires_verified_account(client, make_user):
    with client.websocket_connect(WS) as ws:
        ws.send_json({"type": "auth", "token": make_user("unverified").tokens["access_token"]})
        assert close_code(ws) == hub.CLOSE_FORBIDDEN


@pytest.mark.parametrize("change", [
    "UPDATE sessions SET revoked_at = UTC_TIMESTAMP(3) WHERE user_id = %s",
    "UPDATE users SET is_banned = 1 WHERE id = %s",
    "UPDATE users SET state = 'unverified' WHERE id = %s",
])
def test_no_events_after_losing_access(client, buyer, seller, chat, sql, change):
    with client.websocket_connect(WS) as ws:
        auth(ws, buyer)
        sql(change, (buyer.id,))
        hub.publish({buyer.id: {"type": "message", "message": "tajne"}})
        assert close_code(ws) == hub.CLOSE_UNAUTHORIZED


def test_idle_socket_is_closed_after_logout(client, buyer, monkeypatch):
    monkeypatch.setattr(hub, "SESSION_CHECK_SECONDS", 0.05)
    with client.websocket_connect(WS) as ws:
        auth(ws, buyer)
        assert buyer.delete("/api/auth/logout").status_code == 200
        assert close_code(ws) == hub.CLOSE_UNAUTHORIZED


def test_connection_limit_and_cleanup(client, buyer, monkeypatch):
    monkeypatch.setattr(hub, "MAX_CONNECTIONS_PER_USER", 1)
    with client.websocket_connect(WS) as ws:
        auth(ws, buyer)
        with client.websocket_connect(WS) as extra:
            extra.send_json({"type": "auth", "token": buyer.tokens["access_token"]})
            assert close_code(extra) == hub.CLOSE_TOO_MANY
    deadline = time.monotonic() + 2
    while hub._connections and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not hub._connections


def test_message_is_saved_when_publishing_fails(client, buyer, seller, chat, monkeypatch):
    def broken(_):
        raise RuntimeError("baza nie działa")

    with client.websocket_connect(WS) as ws:
        auth(ws, seller)
        monkeypatch.setattr(hub, "_active_sessions", broken)
        assert send(buyer, chat, "Zapisane").status_code == 201
    assert bodies(seller, chat)[0][-1] == "Zapisane"
