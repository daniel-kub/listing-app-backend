from typing import Annotated

import bcrypt  # type: ignore
from pydantic import AfterValidator  # type: ignore

MIN_LENGTH = 8
MAX_BYTES = 72  # limit bcrypt; bcrypt 5.x rzuca ValueError dla dłuższych haseł


def _validate_new_password(value: str) -> str:
    if len(value) < MIN_LENGTH:
        raise ValueError(f"Hasło musi mieć co najmniej {MIN_LENGTH} znaków")
    if len(value.encode("utf-8")) > MAX_BYTES:
        raise ValueError(f"Hasło może mieć maksymalnie {MAX_BYTES} bajtów")
    return value


# Typ pola dla nowo ustawianych haseł (rejestracja, reset).
NewPassword = Annotated[str, AfterValidator(_validate_new_password)]


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


# Hash porównywany, gdy użytkownik nie istnieje, żeby czas odpowiedzi
# nie zdradzał, czy konto jest w bazie.
_DUMMY_HASH = hash_password("dummy-password-for-timing")


def verify_password(password: str, password_hash: str | None) -> bool:
    encoded = password.encode("utf-8")
    if len(encoded) > MAX_BYTES:
        return False
    if not password_hash:
        bcrypt.checkpw(encoded, _DUMMY_HASH.encode("utf-8"))
        return False
    return bcrypt.checkpw(encoded, password_hash.encode("utf-8"))
