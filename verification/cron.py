"""Weryfikacja oczekujących ogłoszeń przez JEV (Claude, patrz verification/jev.py).

Normalnie działa w tle procesu FastAPI (`verification_loop`, startowane w lifespan w main.py,
gdy AI_VERIFICATION_MODE=true). Można też uruchamiać osobno, np. z crona co minutę:

    * * * * * cd /ścieżka/do/listing-app-backend && .venv/bin/python -m verification.cron >> jev-cron.log 2>&1

Każde ogłoszenie jest najpierw „zajmowane” (`pending` → `processing`, FOR UPDATE SKIP LOCKED),
więc nakładające się uruchomienia crona nie zweryfikują tego samego ogłoszenia dwa razy.
Ogłoszenie, które utknęło w `processing` (np. proces padł), wraca do kolejki po
STALE_MINUTES; po MAX_ATTEMPTS nieudanych próbach zostaje w `pending` do ręcznego sprawdzenia.
Awaria samego Claude API nie zużywa prób: przebieg się kończy, a ogłoszenie czeka na następny.
"""
import json
import logging
import random
import asyncio
import sys
import threading
import time

from mysql.connector.errors import DatabaseError  # type: ignore

import config
import db
from listing.images import LISTING_IMAGES_DIR
from verification.jev import VerifierUnavailable, verify_listing

log = logging.getLogger("verification.cron")

MAX_ATTEMPTS = 3
STALE_MINUTES = 10
MAX_RUN_SECONDS = 50  # nie dłużej niż odstęp crona, żeby uruchomienia się nie piętrzyły
LOOP_INTERVAL_SECONDS = 10  # przerwa między przebiegami w tle FastAPI
NOTE_MAX_LENGTH = 500


_CLAIMABLE = (
    "verification_attempts < %s AND (verification_status = 'pending' "
    "OR (verification_status = 'processing' "
    "    AND verification_started_at < UTC_TIMESTAMP(3) - INTERVAL %s MINUTE))"
)
_DEADLOCK_ERRNOS = (1205, 1213)  # lock wait timeout, deadlock


def _try_claim(skip: set[str]) -> str | None:
    # Kandydaci bez blokady, potem blokada tylko po kluczu głównym: blokowanie przez indeks
    # (verification_status, created_at) i zmiana tej kolumny kończyły się deadlockiem
    # przy dwóch równoległych uruchomieniach.
    with db.cursor() as cursor:
        cursor.execute(
            f"SELECT id FROM listings WHERE {_CLAIMABLE} ORDER BY created_at LIMIT 20",
            (MAX_ATTEMPTS, STALE_MINUTES),
        )
        candidates = [row[0] for row in cursor.fetchall()]

    for listing_id in candidates:
        if listing_id in skip:
            continue
        with db.cursor(transaction=True) as cursor:
            cursor.execute(
                f"SELECT id FROM listings WHERE id = %s AND {_CLAIMABLE} FOR UPDATE SKIP LOCKED",
                (listing_id, MAX_ATTEMPTS, STALE_MINUTES),
            )
            if cursor.fetchone() is None:
                continue  # zajęte przez inne uruchomienie albo już zweryfikowane
            cursor.execute(
                "UPDATE listings SET verification_status = 'processing', "
                "verification_started_at = UTC_TIMESTAMP(3), "
                "verification_attempts = verification_attempts + 1 WHERE id = %s",
                (listing_id,),
            )
            return listing_id
    return None


def _claim_next(skip: set[str]) -> str | None:
    for attempt in range(5):
        try:
            return _try_claim(skip)
        except DatabaseError as exc:
            if exc.errno not in _DEADLOCK_ERRNOS or attempt == 4:
                raise
            time.sleep(random.uniform(0.05, 0.3))
    return None


def _load_listing(listing_id: str) -> dict:
    with db.cursor(dictionary=True) as cursor:
        cursor.execute(
            "SELECT l.id, l.user_id, l.name, l.price, l.description, c.name AS category "
            "FROM listings l JOIN categories c ON c.id = l.category_id WHERE l.id = %s",
            (listing_id,),
        )
        listing = cursor.fetchone()
        cursor.execute(
            "SELECT f.name, lf.value FROM listing_filters lf JOIN filters f ON f.id = lf.filter_id "
            "WHERE lf.listing_id = %s ORDER BY f.id",
            (listing_id,),
        )
        listing["filters"] = [{"name": r["name"], "value": json.loads(r["value"])} for r in cursor.fetchall()]
        cursor.execute(
            "SELECT file_name FROM listing_images WHERE listing_id = %s ORDER BY position",
            (listing_id,),
        )
        listing["images"] = [str(LISTING_IMAGES_DIR / r["file_name"]) for r in cursor.fetchall()]
    return listing


def _finish(listing_id: str, status: str, note: str | None):
    with db.cursor() as cursor:
        cursor.execute(
            "UPDATE listings SET verification_status = %s, verification_note = %s, "
            "verification_finished_at = UTC_TIMESTAMP(3) "
            "WHERE id = %s AND verification_status = 'processing'",
            (status, note[:NOTE_MAX_LENGTH] if note else None, listing_id),
        )


def _release(listing_id: str, *, count_attempt: bool = True):
    """Błąd JEV-a: ogłoszenie wraca do kolejki. Licznik prób zwiększyło już zajęcie ogłoszenia."""
    with db.cursor() as cursor:
        cursor.execute(
            "UPDATE listings SET verification_status = 'pending', "
            "verification_attempts = verification_attempts - %s "
            "WHERE id = %s AND verification_status = 'processing' AND verification_attempts > 0",
            (0 if count_attempt else 1, listing_id),
        )


def run(stop: threading.Event | None = None) -> int:
    started = time.monotonic()
    done = 0
    failed: set[str] = set()  # kolejna próba dopiero w następnym uruchomieniu crona
    while time.monotonic() - started < MAX_RUN_SECONDS and not (stop and stop.is_set()):
        listing_id = _claim_next(failed)
        if listing_id is None:
            break
        try:
            verdict = verify_listing(_load_listing(listing_id))
        except VerifierUnavailable as exc:
            log.error("Claude API niedostępne (%s), ogłoszenia czekają na następny przebieg", exc)
            _release(listing_id, count_attempt=False)
            break
        except Exception:
            log.exception("JEV nie zweryfikował ogłoszenia %s", listing_id)
            _release(listing_id)
            failed.add(listing_id)
            continue
        status = "accepted" if verdict.accepted else "rejected"
        _finish(listing_id, status, verdict.note)
        log.info("Ogłoszenie %s: %s", listing_id, status)
        done += 1
    return done


def accept_waiting() -> int:
    """AI_VERIFICATION_MODE=false wyłącza każdą weryfikację: ogłoszenia, które czekały na JEV
    (z czasu, gdy tryb był włączony), są akceptowane od razu, żeby nie zostały ukryte na zawsze."""
    with db.cursor() as cursor:
        cursor.execute(
            "UPDATE listings SET verification_status = 'accepted', verification_note = NULL, "
            "verification_finished_at = UTC_TIMESTAMP(3) "
            "WHERE verification_status IN ('pending', 'processing')"
        )
        return cursor.rowcount


async def verification_loop():
    """Pętla w tle FastAPI. Przy kilku workerach każdy ma swoją — SKIP LOCKED pilnuje,
    żeby to samo ogłoszenie nie było weryfikowane dwa razy."""
    stop = threading.Event()
    try:
        while True:
            try:
                done = await asyncio.to_thread(run, stop)
                if done:
                    log.info("Liczba zweryfikowanych ogłoszeń: %s", done)
            except Exception:
                log.exception("Weryfikacja ogłoszeń nie powiodła się")
            await asyncio.sleep(LOOP_INTERVAL_SECONDS)
    finally:
        # Przy zamykaniu wątek kończy bieżące ogłoszenie i nie bierze kolejnego.
        stop.set()


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not config.AI_VERIFICATION_MODE:
        log.info("AI_VERIFICATION_MODE=false — weryfikacja wyłączona, zaakceptowano %s "
                 "oczekujących ogłoszeń", accept_waiting())
        return
    done = run()
    if done:
        log.info("Liczba zweryfikowanych ogłoszeń: %s", done)


if __name__ == "__main__":
    sys.exit(main())
