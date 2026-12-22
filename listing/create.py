import json
import uuid
from decimal import Decimal
from typing import Annotated, Any

from fastapi import HTTPException, UploadFile, status  # type: ignore
from pydantic import BaseModel, Field, Json, StringConstraints, field_validator  # type: ignore

import config
import db
from listing.images import MAX_IMAGES, delete_images, save_images, to_webp

MIN_IMAGES = 1


class CreateListingForm(BaseModel):
    """Pola formularza multipart/form-data (zdjęcia idą osobno jako `images`)."""

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)]
    price: Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]
    category_id: int = Field(gt=0)  # kategoria jest obowiązkowa
    description: Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)] | None = None
    # Filtry są opcjonalne: JSON {"<filter_id>": wartość}, np. {"1": "używany", "6": 42}
    filters: Json[dict[int, Any]] | None = None

    @field_validator("description")
    @classmethod
    def _empty_description(cls, value):
        return value or None


def _invalid(code: str, message: str, **extra):
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        detail={"code": code, "message": message, **extra},
    )


def _is_number(value) -> bool:
    # Granica odrzuca też NaN, nieskończoność i liczby za duże dla bazy.
    return isinstance(value, (int, float)) and not isinstance(value, bool) and -1e15 < value < 1e15


def _valid_filter_value(definition: dict, value) -> bool:
    kind = definition.get("type")
    if kind == "select":
        return isinstance(value, str) and value in definition.get("options", [])
    if kind == "range":
        if not _is_number(value):
            return False
        low, high = definition.get("min"), definition.get("max")
        return (low is None or value >= low) and (high is None or value <= high)
    if kind == "boolean":
        return isinstance(value, bool)
    return False


def _check_category(cursor, category_id: int):
    cursor.execute(
        "SELECT EXISTS(SELECT 1 FROM categories c WHERE c.parent_id = %s) AS has_children "
        "FROM categories WHERE id = %s",
        (category_id, category_id),
    )
    row = cursor.fetchone()
    if row is None:
        raise _invalid("CATEGORY_NOT_FOUND", "Wybrana kategoria nie istnieje.")
    if row["has_children"]:
        raise _invalid("CATEGORY_NOT_LEAF", "Wybierz podkategorię.")


def _allowed_filters(cursor, category_id: int) -> dict[int, dict]:
    """Filtry kategorii razem z odziedziczonymi po kategoriach nadrzędnych."""
    cursor.execute(
        "WITH RECURSIVE path (id, parent_id) AS ("
        "  SELECT id, parent_id FROM categories WHERE id = %s"
        "  UNION ALL"
        "  SELECT c.id, c.parent_id FROM categories c JOIN path p ON c.id = p.parent_id"
        ") "
        "SELECT DISTINCT f.id, f.name, f.definition FROM path p "
        "JOIN category_filters cf ON cf.category_id = p.id "
        "JOIN filters f ON f.id = cf.filter_id",
        (category_id,),
    )
    return {
        row["id"]: {
            "name": row["name"],
            "definition": json.loads(row["definition"]) if isinstance(row["definition"], (str, bytes)) else row["definition"],
        }
        for row in cursor.fetchall()
    }


def _check_filters(allowed: dict[int, dict], filters: dict[int, Any]):
    for filter_id, value in filters.items():
        filter_ = allowed.get(filter_id)
        if filter_ is None:
            raise _invalid(
                "FILTER_NOT_ALLOWED", "Ten filtr nie pasuje do wybranej kategorii.", filter_id=filter_id
            )
        if not _valid_filter_value(filter_["definition"], value):
            raise _invalid(
                "INVALID_FILTER_VALUE",
                f"Nieprawidłowa wartość filtra „{filter_['name']}”.",
                filter_id=filter_id,
            )


def create_listing(user_id: str, data: CreateListingForm, uploads: list[UploadFile]):
    if not MIN_IMAGES <= len(uploads) <= MAX_IMAGES:
        raise _invalid(
            "INVALID_IMAGE_COUNT", f"Dodaj od {MIN_IMAGES} do {MAX_IMAGES} zdjęć."
        )
    filters = data.filters or {}

    # Najpierw tanie sprawdzenia w bazie, dopiero potem kompresja zdjęć.
    with db.cursor(dictionary=True) as cursor:
        _check_category(cursor, data.category_id)
        if filters:
            _check_filters(_allowed_filters(cursor, data.category_id), filters)

    file_names = save_images([to_webp(upload, index) for index, upload in enumerate(uploads)])

    listing_id = str(uuid.uuid4())
    verification_status = "pending" if config.AI_VERIFICATION_MODE else "accepted"
    try:
        with db.cursor(transaction=True) as cursor:
            cursor.execute(
                "INSERT INTO listings "
                "(id, user_id, name, price, category_id, description, verification_status) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (listing_id, user_id, data.name, data.price, data.category_id, data.description,
                 verification_status),
            )
            if filters:
                cursor.executemany(
                    "INSERT INTO listing_filters (listing_id, filter_id, value) VALUES (%s, %s, %s)",
                    [(listing_id, fid, json.dumps(value, ensure_ascii=False)) for fid, value in filters.items()],
                )
            cursor.executemany(
                "INSERT INTO listing_images (listing_id, file_name, position) VALUES (%s, %s, %s)",
                [(listing_id, name, position) for position, name in enumerate(file_names)],
            )
    except BaseException:
        delete_images(file_names)
        raise

    return {
        "id": listing_id,
        "name": data.name,
        "price": data.price,
        "category_id": data.category_id,
        "description": data.description,
        "filters": [{"filter_id": fid, "value": value} for fid, value in filters.items()],
        "verification_status": verification_status,
        "images": [{"file_name": name, "position": position} for position, name in enumerate(file_names)],
    }
