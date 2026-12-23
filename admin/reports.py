"""Rozpatrywanie zgłoszeń (`/api/admin/reports`).

Admin nie ma dostępu do rozmów. Wyjątkiem jest rozmowa zgłoszona przez jej uczestnika,
i to tylko do ostatniej wiadomości z chwili zgłoszenia.
"""
from typing import Annotated, Literal

from fastapi import HTTPException, status  # type: ignore
from pydantic import BaseModel, Field, StringConstraints  # type: ignore

import db
from chat.conversations import message_image_data

MAX_PAGE_SIZE = 100


class ReportQuery(BaseModel):
    limit: int = Field(default=20, ge=1, le=MAX_PAGE_SIZE)
    offset: int = Field(default=0, ge=0, le=1_000_000)
    status: Literal["open", "resolved", "dismissed"] | None = None
    target_type: Literal["user", "listing", "conversation"] | None = None
    user_id: str | None = None  # zgłoszenia na tę osobę
    sort: Literal["newest", "oldest"] = "newest"


class ReportMessageQuery(BaseModel):
    limit: int = Field(default=50, ge=1, le=MAX_PAGE_SIZE)
    before: int | None = Field(default=None, gt=0, lt=2**63)


class ReportStatusData(BaseModel):
    status: Literal["open", "resolved", "dismissed"]  # open = ponowne otwarcie
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None = None


def _error(http_status: int, code: str, message: str):
    return HTTPException(status_code=http_status, detail={"code": code, "message": message})


def _not_found():
    return _error(status.HTTP_404_NOT_FOUND, "REPORT_NOT_FOUND", "Nie znaleziono zgłoszenia.")


_REPORTS = (
    "SELECT r.id, r.target_type, r.reason, r.description, r.status, r.admin_note, r.created_at, r.handled_at, "
    "  r.listing_id, r.listing_name, r.conversation_id, "
    "  r.reporter_id, a.email AS reporter_email, ap.username AS reporter_username, a.is_banned AS reporter_banned, "
    "  r.reported_user_id, b.email AS reported_email, bp.username AS reported_username, b.is_banned AS reported_banned, "
    "  r.handled_by, h.email AS handler_email "
    "FROM reports r "
    "JOIN users a ON a.id = r.reporter_id LEFT JOIN profiles ap ON ap.id = a.id "
    "JOIN users b ON b.id = r.reported_user_id LEFT JOIN profiles bp ON bp.id = b.id "
    "LEFT JOIN users h ON h.id = r.handled_by "
)


def _report(row: dict) -> dict:
    def person(prefix: str, user_id: str):
        return {"id": user_id, "email": row[f"{prefix}_email"], "username": row[f"{prefix}_username"],
                "is_banned": bool(row[f"{prefix}_banned"])}

    return {
        "id": row["id"],
        "target_type": row["target_type"],
        "reason": row["reason"],
        "description": row["description"],
        "status": row["status"],
        "admin_note": row["admin_note"],
        "created_at": row["created_at"],
        "handled_at": row["handled_at"],
        "handled_by": {"id": row["handled_by"], "email": row["handler_email"]} if row["handled_by"] else None,
        "reporter": person("reporter", row["reporter_id"]),
        "reported_user": person("reported", row["reported_user_id"]),
        # `id` = null: ogłoszenie zostało usunięte. Przy rozmowie to ogłoszenie, którego dotyczyła.
        "listing": {"id": row["listing_id"], "name": row["listing_name"]} if row["listing_name"] is not None else None,
        "has_messages": row["conversation_id"] is not None,
    }


def list_reports(query: ReportQuery):
    conditions, params = ["TRUE"], []
    for column, value in (("r.status", query.status), ("r.target_type", query.target_type),
                          ("r.reported_user_id", query.user_id)):
        if value is not None:
            conditions.append(f"{column} = %s")
            params.append(value)
    direction = "DESC" if query.sort == "newest" else "ASC"
    with db.cursor(dictionary=True) as cursor:
        cursor.execute(
            f"{_REPORTS} WHERE {' AND '.join(conditions)} "
            f"ORDER BY r.created_at {direction}, r.id {direction} LIMIT %s OFFSET %s",
            (*params, query.limit + 1, query.offset),  # +1: czy jest następna strona
        )
        rows = cursor.fetchall()
    return {
        "items": [_report(row) for row in rows[:query.limit]],
        "next_offset": query.offset + query.limit if len(rows) > query.limit else None,
    }


def get_report(report_id: str):
    with db.cursor(dictionary=True) as cursor:
        cursor.execute(f"{_REPORTS} WHERE r.id = %s", (report_id,))
        row = cursor.fetchone()
    if row is None:
        raise _not_found()
    return _report(row)


def report_messages(report_id: str, query: ReportMessageQuery):
    with db.cursor(dictionary=True) as cursor:
        cursor.execute("SELECT conversation_id, last_message_id FROM reports WHERE id = %s", (report_id,))
        report = cursor.fetchone()
        if report is None:
            raise _not_found()
        if report["conversation_id"] is None:
            raise _error(status.HTTP_409_CONFLICT, "NOT_A_CONVERSATION", "To zgłoszenie nie dotyczy rozmowy.")
        cursor.execute(
            "SELECT m.id, m.body, m.created_at, m.sender_id, p.username, "
            "i.file_name AS image_file_name, i.width AS image_width, i.height AS image_height FROM messages m "
            "LEFT JOIN message_images i ON i.message_id = m.id "
            "LEFT JOIN profiles p ON p.id = m.sender_id "
            "WHERE m.conversation_id = %s AND m.id <= %s AND m.id < %s ORDER BY m.id DESC LIMIT %s",
            (report["conversation_id"], report["last_message_id"], query.before or 2**63 - 1, query.limit + 1),
        )
        rows = cursor.fetchall()
    return {
        "items": [
            {"id": row["id"], "body": row["body"],
             "image": message_image_data(row, f"/api/admin/reports/{report_id}/messages/{row['id']}/image"),
             "created_at": row["created_at"],
             "sender": {"id": row["sender_id"], "username": row["username"]}}
            for row in reversed(rows[:query.limit])
        ],
        "has_more": len(rows) > query.limit,
    }


def set_report_status(admin_id: str, report_id: str, data: ReportStatusData):
    is_open = data.status == "open"
    with db.cursor(transaction=True) as cursor:
        cursor.execute("SELECT 1 FROM reports WHERE id = %s FOR UPDATE", (report_id,))
        if cursor.fetchone() is None:
            raise _not_found()
        cursor.execute(
            "UPDATE reports SET status = %s, admin_note = %s, handled_by = %s, "
            "handled_at = IF(%s, NULL, UTC_TIMESTAMP(3)) WHERE id = %s",
            (data.status, data.note or None, None if is_open else admin_id, is_open, report_id),
        )
    return get_report(report_id)
