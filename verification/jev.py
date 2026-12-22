"""JEV — weryfikacja ogłoszeń przez AI.

Na razie zaślepka: „myśli” 5 sekund i akceptuje każde ogłoszenie. Docelowo tu trafi
wywołanie JEV-a z danymi z `listing` (patrz `verification/cron.py::_load_listing`).
"""
import time
from dataclasses import dataclass

THINKING_SECONDS = 5


@dataclass
class Verdict:
    accepted: bool
    note: str | None = None  # uzasadnienie, maks. 500 znaków (verification_note)


def verify_listing(listing: dict) -> Verdict:
    """`listing`: id, user_id, name, price, description, category (nazwa),
    filters [{name, value}], images [ścieżki do plików .webp]."""
    time.sleep(THINKING_SECONDS)
    return Verdict(accepted=True)
