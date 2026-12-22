from concurrent.futures import ThreadPoolExecutor

import pytest

from conftest import error_code
from report import create as report_create

REPORT = "/api/report"
REPORTS = "/api/admin/reports"


@pytest.fixture
def admin(make_user):
    return make_user("admin")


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
    return buyer.post("/api/chat", json={"listing_id": listing, "body": "pierwsza"}).json()["conversation_id"]


def send(user, chat_id, body="x"):
    return user.post(f"/api/chat/{chat_id}/messages", json={"body": body})


def report(user, reason="spam", **data):
    return user.post(REPORT, json={"reason": reason, **data})


# --- blokowanie ---

def test_block_stops_messages_both_ways(buyer, seller, chat, listing):
    for _ in range(2):  # idempotentne
        assert seller.put(f"/api/user/{buyer.id}/block").status_code == 204
    blocked = send(buyer, chat)
    assert (blocked.status_code, error_code(blocked)) == (409, "RECIPIENT_UNAVAILABLE")
    assert buyer.post("/api/chat", json={"listing_id": listing, "body": "x"}).status_code == 409
    assert error_code(send(seller, chat)) == "USER_BLOCKED"
    mine, theirs = (user.get(f"/api/chat/{chat}").json() for user in (seller, buyer))
    assert (mine["can_send"], mine["blocked_by_me"]) == (False, True)
    assert (theirs["can_send"], theirs["blocked_by_me"]) == (False, False)
    assert seller.get(f"/api/user/{buyer.id}").json()["is_blocked"] is True
    assert buyer.get(f"/api/user/{seller.id}").json()["is_blocked"] is False
    assert [u["id"] for u in seller.get("/api/user/blocked").json()] == [buyer.id]

    assert buyer.delete(f"/api/user/{seller.id}/block").status_code == 204  # cudzej blokady nie zdejmie
    assert send(buyer, chat).status_code == 409
    assert seller.delete(f"/api/user/{buyer.id}/block").status_code == 204
    assert send(buyer, chat).status_code == 201


def test_invalid_block(buyer):
    assert error_code(buyer.put(f"/api/user/{buyer.id}/block")) == "CANNOT_BLOCK_SELF"
    assert buyer.put("/api/user/brak/block").status_code == 404


# --- zgłaszanie ---

def test_report_targets(admin, buyer, seller, listing, chat):
    assert report(buyer, user_id=seller.id).status_code == 201
    assert report(buyer, "scam", listing_id=listing, description="Oszust").status_code == 201
    assert report(seller, "harassment", conversation_id=chat).status_code == 201
    third, second, first = admin.get(REPORTS).json()["items"]
    assert (first["target_type"], first["listing"], first["has_messages"]) == ("user", None, False)
    assert (second["target_type"], second["listing"], second["description"]) == (
        "listing", {"id": listing, "name": "Rower"}, "Oszust")
    assert (third["target_type"], third["reporter"]["id"], third["reported_user"]["id"], third["has_messages"]) == (
        "conversation", seller.id, buyer.id, True)
    assert admin.get("/api/admin/stats").json()["open_reports"] == 3


@pytest.mark.parametrize("data", [
    {}, {"user_id": "a", "listing_id": "b"}, {"user_id": "a", "reason": "zly"},
    {"user_id": "a", "reason": "other", "description": "  "}, {"user_id": "a", "description": "x" * 1001},
])
def test_invalid_report(buyer, data):
    assert report(buyer, **data).status_code == 422


def test_only_visible_things_can_be_reported(buyer, seller, make_user, make_listing, chat, listing, sql):
    stranger = make_user()
    for data, code in (({"user_id": "brak"}, "USER_NOT_FOUND"),
                       ({"listing_id": make_listing(seller, status="pending")}, "LISTING_NOT_FOUND"),
                       ({"conversation_id": chat}, "CONVERSATION_NOT_FOUND")):
        response = report(stranger, **data)
        assert (response.status_code, error_code(response)) == (404, code)
    for data in ({"user_id": seller.id}, {"listing_id": listing}):
        assert error_code(report(seller, **data)) == "CANNOT_REPORT_SELF"
    assert sql("SELECT id FROM reports") == []


def test_duplicates_and_limit(admin, buyer, seller, make_user, monkeypatch):
    with ThreadPoolExecutor(5) as pool:
        codes = sorted(r.status_code for r in pool.map(lambda _: report(buyer, user_id=seller.id), range(5)))
    assert codes == [201] + [409] * 4
    [item] = admin.get(REPORTS).json()["items"]
    assert admin.put(f"{REPORTS}/{item['id']}/status", json={"status": "dismissed"}).status_code == 200
    assert report(buyer, user_id=seller.id).status_code == 201  # po rozpatrzeniu można znowu
    monkeypatch.setattr(report_create._limiter, "limit", 2)
    assert report(buyer, user_id=make_user().id).status_code == 429


# --- panel ---

def test_admin_sees_only_reported_messages(admin, buyer, seller, chat, make_listing):
    send(seller, chat, "druga")
    report(seller, "harassment", conversation_id=chat)
    send(buyer, chat, "po zgłoszeniu")
    report(seller, user_id=buyer.id)
    about_user, about_chat = admin.get(REPORTS).json()["items"]
    page = admin.get(f"{REPORTS}/{about_chat['id']}/messages").json()
    assert [(m["body"], m["sender"]["id"]) for m in page["items"]] == [("pierwsza", buyer.id), ("druga", seller.id)]
    last = admin.get(f"{REPORTS}/{about_chat['id']}/messages", params={"limit": 1}).json()
    assert ([m["body"] for m in last["items"]], last["has_more"]) == (["druga"], True)
    older = admin.get(f"{REPORTS}/{about_chat['id']}/messages", params={"before": last["items"][0]["id"]}).json()
    assert ([m["body"] for m in older["items"]], older["has_more"]) == (["pierwsza"], False)
    assert error_code(admin.get(f"{REPORTS}/{about_user['id']}/messages")) == "NOT_A_CONVERSATION"
    assert admin.get(f"/api/chat/{chat}/messages").status_code == 404


def test_handling(admin, buyer, seller, listing):
    report(buyer, listing_id=listing)
    [item] = admin.get(REPORTS, params={"status": "open", "user_id": seller.id, "target_type": "listing"}).json()["items"]
    url = f"{REPORTS}/{item['id']}"
    assert admin.delete(f"/api/admin/listings/{listing}").status_code == 204
    done = admin.put(f"{url}/status", json={"status": "resolved", "note": "Usunięte"}).json()
    assert (done["status"], done["admin_note"], done["handled_by"]["id"]) == ("resolved", "Usunięte", admin.id)
    assert done["handled_at"] and done["listing"] == {"id": None, "name": "Rower"}
    assert admin.get(REPORTS, params={"status": "open"}).json() == {"items": [], "next_offset": None}
    again = admin.put(f"{url}/status", json={"status": "open"}).json()
    assert (again["handled_by"], again["handled_at"]) == (None, None)
    for response in (admin.get(f"{REPORTS}/brak"), admin.get(f"{REPORTS}/brak/messages"),
                     admin.put(f"{REPORTS}/brak/status", json={"status": "open"})):
        assert (response.status_code, error_code(response)) == (404, "REPORT_NOT_FOUND")
