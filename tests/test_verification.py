import base64
import json
import threading
import time
from collections import Counter
from decimal import Decimal

import anthropic
import httpx2
import pytest

from conftest import error_code
from verification import cron, jev
from verification.jev import VerifierUnavailable, Verdict


@pytest.fixture
def status(sql):
    def get(listing_id):
        [row] = sql("SELECT verification_status AS s, verification_note AS note, verification_attempts AS n "
                    "FROM listings WHERE id = %s", (listing_id,))
        return row["s"], row["note"], row["n"]
    return get


def judge(monkeypatch, function):
    monkeypatch.setattr(cron, "verify_listing", function)


def test_verdicts_and_data_passed_to_jev(user, make_listing, monkeypatch, status):
    good = make_listing(user, "Dobre", category_id=19, status="pending", filters={1: "nowy"})
    bad = make_listing(user, "Złe", status="pending")
    seen = {}

    def verify(listing):
        seen[listing["id"]] = listing
        return Verdict(listing["name"] == "Dobre", None if listing["name"] == "Dobre" else "x" * 600)

    judge(monkeypatch, verify)
    assert cron.run() == 2
    assert status(good) == ("accepted", None, 1)
    assert status(bad) == ("rejected", "x" * 500, 1)
    assert (seen[good]["category"], seen[good]["filters"]) == ("Obuwie", [{"name": "Stan", "value": "nowy"}])


def fake_claude(monkeypatch, respond):
    """Prawdziwe SDK, podmieniony tylko transport HTTP. Zwraca listę wysłanych żądań."""
    requests = []

    def handle(request):
        requests.append(json.loads(request.content))
        return respond(request)

    client = anthropic.Anthropic(
        api_key="test", max_retries=0, http_client=httpx2.Client(transport=httpx2.MockTransport(handle)),
    )
    monkeypatch.setattr(jev, "_client", lambda: client)
    return requests


def answer(text, stop_reason="end_turn"):
    return lambda request: httpx2.Response(200, json={
        "id": "msg_1", "type": "message", "role": "assistant", "model": jev.MODEL, "stop_reason": stop_reason,
        "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1},
        "content": [{"type": "thinking", "thinking": "", "signature": "x"}, {"type": "text", "text": text}],
    })


@pytest.fixture
def listing(tmp_path, image):
    path = tmp_path / "a.webp"
    path.write_bytes(image(fmt="WEBP"))
    return {"id": "tajne-id", "user_id": "tajny-autor", "name": "Buty", "price": Decimal("10.50"),
            "description": None, "category": "Obuwie", "filters": [{"name": "Stan", "value": "nowy"}],
            "images": [str(path)]}


def test_claude_request_and_answers(monkeypatch, listing):
    requests = fake_claude(monkeypatch, answer('{"accepted": true, "note": "zbędna"}'))
    assert jev.verify_listing(listing) == Verdict(True, None)
    [request] = requests
    assert request["model"] == "claude-haiku-5-5"
    assert jev.TERMS_PATH.read_text(encoding="utf-8") in request["system"]
    assert request["output_config"]["format"]["type"] == "json_schema"
    assert request["output_config"]["effort"] == "medium"
    [_, picture, text] = request["messages"][0]["content"]
    assert base64.b64decode(picture["source"]["data"])[8:12] == b"WEBP"
    assert "Buty" in text["text"] and "10.50" in text["text"] and "Obuwie" in text["text"]
    assert "tajn" not in json.dumps(request["messages"])

    fake_claude(monkeypatch, answer('{"accepted": false, "note": "Zasada 1: alkohol"}'))
    assert jev.verify_listing(listing) == Verdict(False, "Zasada 1: alkohol")
    fake_claude(monkeypatch, answer('{"accepted": false, "note": null}'))
    assert jev.verify_listing(listing).note


@pytest.mark.parametrize("text, stop_reason", [
    ("", "refusal"), ('{"accepted": tr', "max_tokens"), ('{"accepted": true, "note": null}', "max_tokens"),
])
def test_no_clear_answer_is_never_an_acceptance(monkeypatch, listing, text, stop_reason):
    fake_claude(monkeypatch, answer(text, stop_reason))
    with pytest.raises(Exception) as error:
        jev.verify_listing(listing)
    assert not isinstance(error.value, VerifierUnavailable)


@pytest.mark.parametrize("code, kind, unavailable", [
    (401, "authentication_error", True), (402, "billing_error", True), (429, "rate_limit_error", True),
    (529, "overloaded_error", True), (400, "billing_error", True), (400, "invalid_request_error", False),
])
def test_api_errors(monkeypatch, listing, code, kind, unavailable):
    body = {"type": "error", "error": {"type": kind, "message": "x"}}
    fake_claude(monkeypatch, lambda request: httpx2.Response(code, json=body))
    with pytest.raises(VerifierUnavailable if unavailable else anthropic.BadRequestError):
        jev.verify_listing(listing)


def test_outage_does_not_use_up_attempts(user, make_listing, monkeypatch, status):
    listings = [make_listing(user, status="pending") for _ in range(2)]
    calls = []

    def verify(listing):
        calls.append(listing["id"])
        raise VerifierUnavailable("HTTP 529")

    judge(monkeypatch, verify)
    for _ in range(5):
        assert cron.run() == 0
    assert len(calls) == 5  # przebieg kończy się na pierwszym błędzie
    assert [status(i) for i in listings] == [("pending", None, 0)] * 2
    judge(monkeypatch, lambda listing: Verdict(True))
    assert cron.run() == 2


def test_errors_are_retried_three_times(user, make_listing, monkeypatch, status):
    broken = make_listing(user, "Zepsute", status="pending")
    fine = make_listing(user, "Dobre", status="pending")

    def verify(listing):
        if listing["name"] == "Zepsute":
            raise RuntimeError("JEV nie działa")
        return Verdict(True)

    judge(monkeypatch, verify)
    assert cron.run() == 1  # błąd jednego nie blokuje reszty
    assert status(fine)[0] == "accepted"
    for _ in range(4):
        cron.run()
    assert status(broken) == ("pending", None, 3)


def test_only_stale_processing_is_reclaimed(user, make_listing, monkeypatch, status, sql):
    fresh, stale = make_listing(user, status="processing"), make_listing(user, status="processing")
    sql("UPDATE listings SET verification_started_at = UTC_TIMESTAMP(3) - INTERVAL IF(id = %s, 11, 9) MINUTE", (stale,))
    judge(monkeypatch, lambda listing: Verdict(True))
    assert cron.run() == 1
    assert (status(stale)[0], status(fresh)[0]) == ("accepted", "processing")


def test_parallel_runs_verify_each_listing_once(user, make_listing, monkeypatch, sql):
    for _ in range(12):
        make_listing(user, status="pending")
    calls = Counter()

    def verify(listing):
        calls[listing["id"]] += 1
        time.sleep(0.02)
        return Verdict(True)

    judge(monkeypatch, verify)
    threads = [threading.Thread(target=cron.run) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(calls) == 12 and set(calls.values()) == {1}
    assert sql("SELECT COUNT(*) AS n FROM listings WHERE verification_status = 'accepted'") == [{"n": 12}]


@pytest.mark.parametrize("state, code", [("pending", 409), ("processing", 409), ("accepted", 200), ("rejected", 200)])
def test_edit_is_blocked_until_verdict(user, make_listing, state, code):
    url = f"/api/listing/{make_listing(user, status=state)}"
    response = user.patch(url, json={"name": "Zmienione"})
    assert response.status_code == code
    if code == 409:
        assert error_code(response) == "LISTING_BEING_VERIFIED"
        assert user.get(url).json()["name"] == "Ogłoszenie"


def test_delete_during_verification(user, make_listing, monkeypatch, sql):
    listing_id = make_listing(user, status="pending")

    def verify(listing):
        assert user.delete(f"/api/listing/{listing_id}").status_code == 204
        return Verdict(True)

    judge(monkeypatch, verify)
    cron.run()
    assert sql("SELECT id FROM listings") == []


def test_accept_waiting(user, make_listing, status):
    listings = {s: make_listing(user, status=s) for s in ("pending", "processing", "rejected")}
    assert cron.accept_waiting() == 2
    assert [status(listings[s])[0] for s in listings] == ["accepted", "accepted", "rejected"]
