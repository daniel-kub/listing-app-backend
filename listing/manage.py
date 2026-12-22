"""Szczegóły, edycja i usuwanie ogłoszenia (`/api/listing/{listing_id}`).

Edytować i usuwać może tylko autor; cudze albo nieistniejące ogłoszenie to 404
`LISTING_NOT_FOUND` (bez zdradzania, że ogłoszenie istnieje).
"""
import json
from decimal import Decimal
from typing import Annotated, Any

from fastapi import HTTPException, status  # type: ignore
from pydantic import BaseModel, Field, StringConstraints, field_validator, model_validator  # type: ignore

import config
import db
from listing.browse import pop_author
from listing.create import _allowed_filters, _check_category, _check_filters
from listing.images import delete_images, image_url


class UpdateListingBody(BaseModel):
    """JSON z polami do zmiany; pominięte pola zostają bez zmian.

    `filters` zastępuje wszystkie filtry ogłoszenia (`{}` albo `null` je czyści). Przy zmianie
    kategorii bez `filters` zostają tylko filtry, które nowa kategoria też ma.
    """

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)] | None = None
    price: Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)] | None = None
    category_id: int | None = Field(default=None, gt=0)
    description: Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)] | None = None
    filters: dict[int, Any] | None = None

    @field_validator("description")
    @classmethod
    def _empty_description(cls, value):
        return value or None

    @model_validator(mode="after")
    def _required_not_null(self):
        # Te kolumny są NOT NULL: można je pominąć, ale nie wyzerować.
        for field in ("name", "price", "category_id"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} nie może być null")
        return self


def _not_found():
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail={"code": "LISTING_NOT_FOUND", "message": "Nie znaleziono ogłoszenia."},
    )


def _load_json(value):
    return json.loads(value) if isinstance(value, (str, bytes)) else value


def _listing_details(cursor, listing_id: str, user_id: str):
    """Ogłoszenie widoczne dla `user_id` (te same zasady co lista) albo None."""
    cursor.execute(
        "SELECT l.id, l.name, l.price, l.category_id, l.description, "
        "  l.verification_status AS status, (l.user_id = %s) AS is_mine, l.created_at, l.updated_at, "
        "  l.user_id AS author_id, p.username, p.avatar_file_name, "
        "  EXISTS (SELECT 1 FROM listing_favorites f WHERE f.listing_id = l.id AND f.user_id = %s) AS is_favorite "
        "FROM listings l JOIN users u ON u.id = l.user_id LEFT JOIN profiles p ON p.id = l.user_id "
        "WHERE l.id = %s AND ((l.verification_status = 'accepted' AND u.is_banned = 0) OR l.user_id = %s)",
        (user_id, user_id, listing_id, user_id),
    )
    listing = cursor.fetchone()
    if listing is None:
        return None
    cursor.execute(
        "SELECT filter_id, value FROM listing_filters WHERE listing_id = %s ORDER BY filter_id",
        (listing_id,),
    )
    filters = [{"filter_id": row["filter_id"], "value": _load_json(row["value"])} for row in cursor.fetchall()]
    cursor.execute(
        "SELECT file_name, position FROM listing_images WHERE listing_id = %s ORDER BY position",
        (listing_id,),
    )
    images = [{"url": image_url(row["file_name"]), "position": row["position"]} for row in cursor.fetchall()]
    author = pop_author(listing)
    return {
        **listing,
        "author": author,
        "is_mine": bool(listing["is_mine"]),
        "is_favorite": bool(listing["is_favorite"]) and not listing["is_mine"],
        "filters": filters,
        "images": images,
    }


def get_listing(user_id: str, listing_id: str):
    with db.cursor(dictionary=True) as cursor:
        listing = _listing_details(cursor, listing_id, user_id)
    if listing is None:
        raise _not_found()
    return listing


def update_listing(user_id: str, listing_id: str, data: UpdateListingBody):
    changes = data.model_fields_set
    with db.cursor(transaction=True, dictionary=True) as cursor:
        # FOR UPDATE: równoległa edycja tego samego ogłoszenia czeka na koniec tej.
        cursor.execute(
            "SELECT category_id, verification_status FROM listings WHERE id = %s AND user_id = %s FOR UPDATE",
            (listing_id, user_id),
        )
        current = cursor.fetchone()
        if current is None:
            raise _not_found()
        if not changes:
            return _listing_details(cursor, listing_id, user_id)
        # Do czasu decyzji treść jest zamrożona, żeby decyzja nie dotyczyła starej wersji.
        if current["verification_status"] in ("pending", "processing"):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "LISTING_BEING_VERIFIED",
                    "message": "Ogłoszenie czeka na weryfikację. Edycja będzie możliwa po jej zakończeniu.",
                },
            )

        category_id = data.category_id if "category_id" in changes else current["category_id"]
        category_changed = category_id != current["category_id"]
        if category_changed:
            _check_category(cursor, category_id)

        columns = {field: getattr(data, field) for field in ("name", "price", "description") if field in changes}
        if category_changed:
            columns["category_id"] = category_id
        # Zmieniona treść musi przejść weryfikację od nowa; inaczej edycja omijałaby JEV-a.
        verification_status = "pending" if config.AI_VERIFICATION_MODE else "accepted"
        assignments = ", ".join(f"{column} = %s" for column in columns)
        cursor.execute(
            f"UPDATE listings SET {assignments}{', ' if assignments else ''}"
            "verification_status = %s, verification_note = NULL, verification_attempts = 0, "
            "verification_started_at = NULL, verification_finished_at = NULL "
            "WHERE id = %s",
            (*columns.values(), verification_status, listing_id),
        )

        if "filters" in changes:
            filters = data.filters or {}
            if filters:
                _check_filters(_allowed_filters(cursor, category_id), filters)
            cursor.execute("DELETE FROM listing_filters WHERE listing_id = %s", (listing_id,))
            if filters:
                cursor.executemany(
                    "INSERT INTO listing_filters (listing_id, filter_id, value) VALUES (%s, %s, %s)",
                    [(listing_id, fid, json.dumps(value, ensure_ascii=False)) for fid, value in filters.items()],
                )
        elif category_changed:
            allowed = list(_allowed_filters(cursor, category_id))
            if allowed:
                placeholders = ", ".join(["%s"] * len(allowed))
                cursor.execute(
                    f"DELETE FROM listing_filters WHERE listing_id = %s AND filter_id NOT IN ({placeholders})",
                    (listing_id, *allowed),
                )
            else:
                cursor.execute("DELETE FROM listing_filters WHERE listing_id = %s", (listing_id,))

        return _listing_details(cursor, listing_id, user_id)


def delete_listing(user_id: str, listing_id: str):
    with db.cursor(transaction=True, dictionary=True) as cursor:
        cursor.execute(
            "SELECT file_name FROM listing_images li JOIN listings l ON l.id = li.listing_id "
            "WHERE l.id = %s AND l.user_id = %s",
            (listing_id, user_id),
        )
        file_names = [row["file_name"] for row in cursor.fetchall()]
        # Zdjęcia i filtry usuwa ON DELETE CASCADE.
        cursor.execute("DELETE FROM listings WHERE id = %s AND user_id = %s", (listing_id, user_id))
        deleted = cursor.rowcount
    if not deleted:
        raise _not_found()
    # Pliki dopiero po zatwierdzeniu transakcji: przy rollbacku zdjęcia muszą zostać.
    delete_images(file_names)
