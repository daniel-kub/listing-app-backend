"""Zgłaszanie użytkownika, ogłoszenia albo rozmowy administracji (rozpatruje je admin/reports.py)."""
import uuid
from typing import Annotated, Literal

from fastapi import HTTPException, status  # type: ignore
from pydantic import BaseModel, StringConstraints, model_validator  # type: ignore

import db
from auth.rate_limit import SlidingWindowLimiter

_limiter = SlidingWindowLimiter(limit=10, window_seconds=60 * 60)

ReportReason = Literal["spam", "scam", "harassment", "inappropriate", "other"]


class CreateReportData(BaseModel):
    """Dokładnie jedno z `user_id`, `listing_id`, `conversation_id`."""

    user_id: str | None = None
    listing_id: str | None = None
    conversation_id: str | None = None
    reason: ReportReason
    description: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None = None

    @model_validator(mode="after")
    def _check(self):
        if sum(v is not None for v in (self.user_id, self.listing_id, self.conversation_id)) != 1:
            raise ValueError("Podaj dokładnie jedno: user_id, listing_id albo conversation_id")
        self.description = self.description or None
        if self.reason == "other" and self.description is None:
            raise ValueError("Opisz powód zgłoszenia (description)")
        return self


def _error(http_status: int, code: str, message: str, headers: dict | None = None):
    return HTTPException(status_code=http_status, detail={"code": code, "message": message}, headers=headers)


def _target(cursor, reporter_id: str, data: CreateReportData) -> dict:
    """Zgłosić można tylko to, co zgłaszający sam widzi."""
    if data.listing_id is not None:
        cursor.execute(
            "SELECT l.user_id AS reported_user_id, l.id AS listing_id, l.name AS listing_name "
            "FROM listings l JOIN users u ON u.id = l.user_id WHERE l.id = %s "
            "AND (l.user_id = %s OR (l.verification_status = 'accepted' AND u.is_banned = 0))",
            (data.listing_id, reporter_id),
        )
        target_type, error = "listing", ("LISTING_NOT_FOUND", "Nie znaleziono ogłoszenia.")
    elif data.conversation_id is not None:
        cursor.execute(
            "SELECT IF(buyer_id = %s, seller_id, buyer_id) AS reported_user_id, id AS conversation_id, "
            "last_message_id, listing_id, listing_name FROM conversations "
            "WHERE id = %s AND (buyer_id = %s OR seller_id = %s) AND last_message_id IS NOT NULL",
            (reporter_id, data.conversation_id, reporter_id, reporter_id),
        )
        target_type, error = "conversation", ("CONVERSATION_NOT_FOUND", "Nie znaleziono rozmowy.")
    else:
        cursor.execute("SELECT id AS reported_user_id FROM users WHERE id = %s AND is_active = 1", (data.user_id,))
        target_type, error = "user", ("USER_NOT_FOUND", "Nie znaleziono użytkownika.")
    row = cursor.fetchone()
    if row is None:
        raise _error(status.HTTP_404_NOT_FOUND, *error)
    return {"listing_id": None, "listing_name": None, "conversation_id": None, "last_message_id": None,
            **row, "target_type": target_type}


def create_report(reporter_id: str, data: CreateReportData):
    retry_after = _limiter.retry_after(reporter_id)
    if retry_after:
        raise _error(
            status.HTTP_429_TOO_MANY_REQUESTS, "TOO_MANY_REPORTS",
            "Wysyłasz zbyt wiele zgłoszeń. Spróbuj ponownie później.", {"Retry-After": str(retry_after)},
        )
    report_id = str(uuid.uuid4())
    with db.cursor(transaction=True, dictionary=True) as cursor:
        # Blokada zgłaszającego: dwa równoległe żądania nie utworzą dwóch takich samych zgłoszeń.
        cursor.execute("SELECT id FROM users WHERE id = %s FOR UPDATE", (reporter_id,))
        cursor.fetchone()
        target = _target(cursor, reporter_id, data)
        if target["reported_user_id"] == reporter_id:
            raise _error(status.HTTP_409_CONFLICT, "CANNOT_REPORT_SELF", "Nie możesz zgłosić siebie.")
        cursor.execute(
            "SELECT 1 FROM reports WHERE reporter_id = %s AND status = 'open' AND target_type = %s "
            "AND reported_user_id = %s AND (target_type = 'user' "
            "  OR (target_type = 'listing' AND listing_id = %s) "
            "  OR (target_type = 'conversation' AND conversation_id = %s))",
            (reporter_id, target["target_type"], target["reported_user_id"], target["listing_id"],
             target["conversation_id"]),
        )
        if cursor.fetchone() is not None:
            raise _error(
                status.HTTP_409_CONFLICT, "ALREADY_REPORTED", "To zgłoszenie już czeka na rozpatrzenie."
            )
        columns = {**target, "id": report_id, "reporter_id": reporter_id, "reason": data.reason,
                   "description": data.description}
        cursor.execute(
            f"INSERT INTO reports ({', '.join(columns)}, created_at) "
            f"VALUES ({', '.join(['%s'] * len(columns))}, UTC_TIMESTAMP(3))",
            tuple(columns.values()),
        )
    _limiter.hit(reporter_id)
    return {"id": report_id, "message": "Dziękujemy za zgłoszenie. Sprawdzi je administracja."}
