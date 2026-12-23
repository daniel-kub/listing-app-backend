"""Trwałe usunięcie własnego konta, potwierdzone kodem z maila.

Kod zamiast hasła, bo konta z Google i GorkaAPI nie mają hasła, a sama skradziona sesja
nie może wystarczyć do skasowania konta.
"""
import random
import time

from fastapi import BackgroundTasks, HTTPException, status  # type: ignore
from mysql.connector.errors import DatabaseError  # type: ignore
from pydantic import BaseModel, Field  # type: ignore

import db
from auth.otp import _INVALID_CODE, OTP_TTL_MINUTES, RESEND_COOLDOWN_SECONDS, _consume_otp, store_otp
from chat.images import CHAT_IMAGES_DIR
from listing.images import LISTING_IMAGES_DIR, delete_images
from message.email import account_deleted_email, delete_account_email
from user.avatar import AVATARS_DIR

PURPOSE_DELETE_ACCOUNT = "delete_account"
_DEADLOCK_ERRNOS = (1205, 1213)  # lock wait timeout, deadlock


class DeleteAccountData(BaseModel):
    code: str = Field(min_length=1, max_length=20)


def _error(http_status: int, code: str, message: str, headers: dict | None = None):
    return HTTPException(status_code=http_status, detail={"code": code, "message": message}, headers=headers)


def _account(cursor, user_id: str) -> dict:
    """Blokuje konto. Wymaga kursora z dictionary=True."""
    cursor.execute("SELECT email, state FROM users WHERE id = %s FOR UPDATE", (user_id,))
    account = cursor.fetchone()
    if account is None:  # równoległe żądanie właśnie je usunęło
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sesja wygasła")
    if account["state"] == "admin":
        # Inaczej mógłby zniknąć ostatni administrator.
        raise _error(
            status.HTTP_409_CONFLICT, "ADMIN_ACCOUNT",
            "Nie można usunąć konta administratora. Najpierw inny administrator musi odebrać mu tę rolę.",
        )
    return account


def request_deletion(user_id: str, background_task: BackgroundTasks) -> dict:
    with db.cursor(transaction=True, dictionary=True) as cursor:
        email = _account(cursor, user_id)["email"]
        code = store_otp(cursor, user_id, PURPOSE_DELETE_ACCOUNT)
    if code is None:
        raise _error(
            status.HTTP_429_TOO_MANY_REQUESTS, "TOO_MANY_CODES",
            "Kod został już wysłany. Sprawdź pocztę albo spróbuj ponownie później.",
            {"Retry-After": str(RESEND_COOLDOWN_SECONDS)},
        )
    background_task.add_task(delete_account_email, email, code, OTP_TTL_MINUTES)
    return {"message": "Wysłaliśmy kod potwierdzający usunięcie konta"}


def confirm_deletion(user_id: str, data: DeleteAccountData, background_task: BackgroundTasks):
    with db.cursor(transaction=True, dictionary=True) as cursor:
        email = _account(cursor, user_id)["email"]
        confirmed = _consume_otp(cursor, email, PURPOSE_DELETE_ACCOUNT, data.code) == user_id
    # Wyjątek dopiero po bloku `with`, żeby licznik błędnych prób został zapisany.
    if not confirmed:
        raise _error(status.HTTP_400_BAD_REQUEST, "INVALID_CODE", _INVALID_CODE)

    _delete(user_id)
    background_task.add_task(account_deleted_email, email)


def _delete(user_id: str):
    for attempt in range(5):
        try:
            files = _delete_rows(user_id)
            break
        except DatabaseError as exc:
            # Ktoś może w tej chwili pisać do usuwanej osoby i trzymać blokadę rozmowy.
            if exc.errno not in _DEADLOCK_ERRNOS or attempt == 4:
                raise
            time.sleep(random.uniform(0.05, 0.3))
    # Pliki dopiero po zatwierdzeniu transakcji: przy rollbacku muszą zostać.
    for names, directory in files:
        delete_images(names, directory)


def _delete_rows(user_id: str) -> list[tuple]:
    """Usuwa konto i zwraca [(nazwy plików, katalog)] do skasowania z dysku."""
    with db.cursor(transaction=True, dictionary=True) as cursor:
        # Blokada konta wstrzymuje nowe ogłoszenia i rozmowy, a blokada rozmów nowe zdjęcia
        # od rozmówców. Dzięki temu lista plików poniżej jest kompletna.
        _account(cursor, user_id)
        cursor.execute(
            "SELECT id FROM conversations WHERE buyer_id = %s OR seller_id = %s FOR UPDATE", (user_id, user_id)
        )
        cursor.fetchall()

        def file_names(query: str, *params) -> list[str]:
            cursor.execute(query, params)
            return [row["file_name"] for row in cursor.fetchall()]

        files = [
            (file_names(
                "SELECT i.file_name FROM listing_images i JOIN listings l ON l.id = i.listing_id "
                "WHERE l.user_id = %s", user_id,
            ), LISTING_IMAGES_DIR),
            (file_names(
                "SELECT avatar_file_name AS file_name FROM profiles "
                "WHERE id = %s AND avatar_file_name IS NOT NULL", user_id,
            ), AVATARS_DIR),
            # Rozmowy znikają w całości, więc także zdjęcia wysłane przez drugą osobę.
            (file_names(
                "SELECT i.file_name FROM message_images i JOIN messages m ON m.id = i.message_id "
                "JOIN conversations c ON c.id = m.conversation_id WHERE c.buyer_id = %s OR c.seller_id = %s",
                user_id, user_id,
            ), CHAT_IMAGES_DIR),
        ]
        # Resztę (sesje, profil, ogłoszenia, rozmowy, zgłoszenia…) usuwa ON DELETE CASCADE.
        cursor.execute("DELETE FROM users WHERE id = %s", (user_id,))
    return files
