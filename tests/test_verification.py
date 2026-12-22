import threading
import time
from collections import Counter

import pytest

from conftest import error_code
from verification import cron, jev
from verification.jev import Verdict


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


def test_stub_accepts(monkeypatch):
    monkeypatch.setattr(jev, "THINKING_SECONDS", 0)
    assert jev.verify_listing({}).accepted is True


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
