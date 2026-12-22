"""Moderacja ogłoszeń z panelu administracyjnego (`/api/admin/listings`), w każdym statusie."""
from typing import Annotated, Literal

from fastapi import HTTPException, status  # type: ignore
from pydantic import BaseModel, Field, NaiveDatetime, StringConstraints, model_validator  # type: ignore

import db
from listing.browse import _text_conditions
from listing.images import image_url
from listing.manage import _load_json, _not_found, delete_listing

MAX_PAGE_SIZE = 100

_SORT = {
    "newest": "l.created_at DESC, l.id DESC",
    "oldest": "l.created_at ASC, l.id ASC",  # kolejka: najdłużej czekające na początku
}


class AdminListingQuery(BaseModel):
    limit: int = Field(default=20, ge=1, le=MAX_PAGE_SIZE)
    offset: int = Field(default=0, ge=0, le=1_000_000)
    status: Literal["pending", "processing", "accepted", "rejected"] | None = None
    user_id: str | None = None
    q: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] | None = None
    sort: Literal["newest", "oldest"] = "newest"


class VerdictData(BaseModel):
    status: Literal["accepted", "rejected"]
    # Powód; wymagany przy odrzuceniu. Limit jak w kolumnie verification_note.
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None = None
    # `updated_at` z obejrzanej wersji: decyzja nie może trafić na treść zmienioną w międzyczasie.
    updated_at: NaiveDatetime

    @model_validator(mode="after")
    def _note_for_rejection(self):
        self.note = self.note or None
        if self.status == "rejected" and self.note is None:
            raise ValueError("Podaj powód odrzucenia (note)")
        return self


_LISTING_COLUMNS = (
    "l.id, l.name, l.price, l.verification_status AS status, l.verification_note, l.verification_attempts, "
    "l.created_at, l.updated_at, l.user_id, u.email, u.is_banned, p.username, "
    "l.category_id, c.name AS category_name"
)
_LISTING_TABLES = (
    "FROM listings l JOIN users u ON u.id = l.user_id "
    "JOIN categories c ON c.id = l.category_id LEFT JOIN profiles p ON p.id = l.user_id"
)


def _listing(row: dict) -> dict:
    row["author"] = {
        "id": row.pop("user_id"),
        "email": row.pop("email"),
        "username": row.pop("username"),
        "is_banned": bool(row.pop("is_banned")),
    }
    return row


def list_all_listings(query: AdminListingQuery):
    conditions, params = ["TRUE"], []
    if query.status is not None:
        conditions.append("l.verification_status = %s")
        params.append(query.status)
    if query.user_id is not None:
        conditions.append("l.user_id = %s")
        params.append(query.user_id)
    if query.q:
        text_conditions, text_params = _text_conditions(query.q)
        conditions += text_conditions
        params += text_params

    with db.cursor(dictionary=True) as cursor:
        cursor.execute(
            f"SELECT {_LISTING_COLUMNS}, "
            "  (SELECT i.file_name FROM listing_images i WHERE i.listing_id = l.id "
            "   ORDER BY i.position LIMIT 1) AS main_image "
            f"{_LISTING_TABLES} WHERE {' AND '.join(conditions)} "
            f"ORDER BY {_SORT[query.sort]} LIMIT %s OFFSET %s",
            (*params, query.limit + 1, query.offset),  # +1: czy jest następna strona
        )
        rows = cursor.fetchall()
    return {
        "items": [{**_listing(row), "main_image": image_url(row["main_image"])} for row in rows[:query.limit]],
        "next_offset": query.offset + query.limit if len(rows) > query.limit else None,
    }


def get_any_listing(listing_id: str):
    with db.cursor(dictionary=True) as cursor:
        cursor.execute(
            f"SELECT {_LISTING_COLUMNS}, l.description, l.verification_finished_at "
            f"{_LISTING_TABLES} WHERE l.id = %s",
            (listing_id,),
        )
        row = cursor.fetchone()
        if row is None:
            raise _not_found()
        cursor.execute(
            "SELECT lf.filter_id, f.name, lf.value FROM listing_filters lf "
            "JOIN filters f ON f.id = lf.filter_id WHERE lf.listing_id = %s ORDER BY lf.filter_id",
            (listing_id,),
        )
        filters = [{**item, "value": _load_json(item["value"])} for item in cursor.fetchall()]
        cursor.execute(
            "SELECT file_name, position FROM listing_images WHERE listing_id = %s ORDER BY position",
            (listing_id,),
        )
        images = [{"url": image_url(i["file_name"]), "position": i["position"]} for i in cursor.fetchall()]
    return {**_listing(row), "filters": filters, "images": images}


def set_verdict(listing_id: str, data: VerdictData):
    """Decyzja admina, możliwa w każdym statusie (także zmiana wcześniejszej decyzji).

    Ma pierwszeństwo przed JEV-em: verification/cron.py zapisuje wynik tylko, gdy
    ogłoszenie nadal jest w `processing`.
    """
    with db.cursor(transaction=True) as cursor:
        cursor.execute("SELECT updated_at FROM listings WHERE id = %s FOR UPDATE", (listing_id,))
        row = cursor.fetchone()
        if row is None:
            raise _not_found()
        if row[0] != data.updated_at:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "LISTING_CHANGED",
                    "message": "Ogłoszenie zmieniło się w międzyczasie. Odśwież je i sprawdź ponownie.",
                },
            )
        cursor.execute(
            "UPDATE listings SET verification_status = %s, verification_note = %s, "
            "verification_finished_at = UTC_TIMESTAMP(3) WHERE id = %s",
            (data.status, data.note, listing_id),
        )
    return get_any_listing(listing_id)


def delete_any_listing(listing_id: str):
    with db.cursor() as cursor:
        cursor.execute("SELECT user_id FROM listings WHERE id = %s", (listing_id,))
        row = cursor.fetchone()
    if row is None:
        raise _not_found()
    delete_listing(row[0], listing_id)
