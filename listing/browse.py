import json
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, Json, StringConstraints  # type: ignore

import db
from listing.create import _invalid, _is_number
from listing.images import image_url
from user.avatar import avatar_url

MAX_PAGE_SIZE = 100

# Tylko te wartości trafiają do ORDER BY; `id` daje stałą kolejność między stronami.
_SORT = {
    "newest": "l.created_at DESC, l.id DESC",
    "price_asc": "l.price ASC, l.created_at DESC, l.id DESC",
    "price_desc": "l.price DESC, l.created_at DESC, l.id DESC",
}

Price = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]


class ListingQuery(BaseModel):
    """Parametry `GET /api/listing`. Wszystkie są opcjonalne i łączą się przez AND."""

    limit: int = Field(default=20, ge=1, le=MAX_PAGE_SIZE)
    offset: int = Field(default=0, ge=0, le=1_000_000)
    mine: bool = False
    favorites: bool = False  # tylko polubione
    user_id: str | None = None  # ogłoszenia jednej osoby (ekran profilu)
    q: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] | None = None
    category_id: int | None = Field(default=None, gt=0)  # razem z podkategoriami
    price_min: Price | None = None
    price_max: Price | None = None
    # JSON {"<filter_id>": warunek}: select "a" albo ["a", "b"] (dowolna z nich),
    # range {"min": 38, "max": 42} (wystarczy jedno) albo liczba, boolean true/false.
    filters: Json[dict[int, Any]] | None = None
    sort: Literal["newest", "price_asc", "price_desc"] = "newest"


def pop_author(row: dict) -> dict:
    """Publiczne dane autora z kolumn author_id, username i avatar_file_name."""
    return {
        "id": row.pop("author_id"),
        "username": row.pop("username"),
        "avatar_url": avatar_url(row.pop("avatar_file_name")),
    }


def _text_conditions(text: str) -> tuple[list[str], list]:
    """Każde słowo musi wystąpić w nazwie albo opisie, bez względu na wielkość liter i ogonki."""
    conditions, params = [], []
    for word in text.split():
        # Kolacja sama zrównuje np. „ó” z „o”, ale nie „ł” z „l”.
        word = word.lower().replace("ł", "l")
        word = word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        conditions.append(
            "(REPLACE(LOWER(l.name), 'ł', 'l') LIKE %s OR REPLACE(LOWER(l.description), 'ł', 'l') LIKE %s)"
        )
        params += [f"%{word}%"] * 2
    return conditions, params


def _filter_condition(definition: dict, value) -> tuple[str, list] | None:
    """Warunek SQL na `lf.value` albo None, gdy wartość nie pasuje do typu filtra."""
    kind = definition.get("type")
    if kind == "select":
        values = value if isinstance(value, list) else [value]
        options = definition.get("options", [])
        if not values or not all(isinstance(v, str) and v in options for v in values):
            return None
        values = list(dict.fromkeys(values))
        return f"JSON_UNQUOTE(lf.value) IN ({', '.join(['%s'] * len(values))})", values
    if kind == "range":
        bounds = value if isinstance(value, dict) else {"min": value, "max": value}
        if not bounds or not bounds.keys() <= {"min", "max"} or not all(map(_is_number, bounds.values())):
            return None
        if len(bounds) == 2 and bounds["min"] > bounds["max"]:
            return None
        parts = [f"CAST(lf.value AS DOUBLE) {'>=' if key == 'min' else '<='} %s" for key in bounds]
        return " AND ".join(parts), list(bounds.values())
    if kind == "boolean" and isinstance(value, bool):
        return "lf.value = CAST(%s AS JSON)", [json.dumps(value)]
    return None


def _filter_conditions(cursor, filters: dict[int, Any]) -> tuple[list[str], list]:
    cursor.execute("SELECT id, name, definition FROM filters")
    known = {row["id"]: row for row in cursor.fetchall()}
    conditions, params = [], []
    for filter_id, value in filters.items():
        filter_ = known.get(filter_id)
        if filter_ is None:
            raise _invalid("FILTER_NOT_FOUND", "Wybrany filtr nie istnieje.", filter_id=filter_id)
        condition = _filter_condition(json.loads(filter_["definition"]), value)
        if condition is None:
            raise _invalid(
                "INVALID_FILTER_VALUE",
                f"Nieprawidłowa wartość filtra „{filter_['name']}”.",
                filter_id=filter_id,
            )
        sql, values = condition
        conditions.append(
            "EXISTS (SELECT 1 FROM listing_filters lf "
            f"WHERE lf.listing_id = l.id AND lf.filter_id = %s AND {sql})"
        )
        params += [filter_id, *values]
    return conditions, params


def _category_with_descendants(cursor, category_id: int) -> list[int]:
    cursor.execute(
        "WITH RECURSIVE tree (id) AS ("
        "  SELECT id FROM categories WHERE id = %s"
        "  UNION ALL"
        "  SELECT c.id FROM categories c JOIN tree t ON c.parent_id = t.id"
        ") SELECT id FROM tree",
        (category_id,),
    )
    ids = [row["id"] for row in cursor.fetchall()]
    if not ids:
        raise _invalid("CATEGORY_NOT_FOUND", "Wybrana kategoria nie istnieje.")
    return ids


def list_listings(user_id: str, query: ListingQuery):
    """Wyszukiwanie ogłoszeń: zaakceptowane innych użytkowników (niezbanowanych)
    oraz wszystkie własne, w każdym stanie weryfikacji — żeby autor widział, co czeka.
    `mine=True` zwraca tylko własne (ekran „Moje ogłoszenia”).
    """
    limit, offset = query.limit, query.offset
    if query.price_min is not None and query.price_max is not None and query.price_min > query.price_max:
        raise _invalid("INVALID_PRICE_RANGE", "Cena minimalna nie może być większa niż maksymalna.")

    # Nawiasy są konieczne: dalsze warunki dochodzą przez AND.
    conditions = [
        "l.user_id = %s" if query.mine
        else "((l.verification_status = 'accepted' AND u.is_banned = 0) OR l.user_id = %s)"
    ]
    params: list = [user_id]
    if query.user_id is not None:
        conditions.append("l.user_id = %s")
        params.append(query.user_id)
    if query.favorites:
        # Własne odpadają: dawniej dało się je polubić i takie wiersze mogą być w bazie.
        conditions.append(
            "l.user_id <> %s AND EXISTS "
            "(SELECT 1 FROM listing_favorites f WHERE f.listing_id = l.id AND f.user_id = %s)"
        )
        params += [user_id, user_id]
    if query.price_min is not None:
        conditions.append("l.price >= %s")
        params.append(query.price_min)
    if query.price_max is not None:
        conditions.append("l.price <= %s")
        params.append(query.price_max)
    if query.q:
        text_conditions, text_params = _text_conditions(query.q)
        conditions += text_conditions
        params += text_params

    with db.cursor(dictionary=True) as cursor:
        if query.category_id is not None:
            category_ids = _category_with_descendants(cursor, query.category_id)
            conditions.append(f"l.category_id IN ({', '.join(['%s'] * len(category_ids))})")
            params += category_ids
        if query.filters:
            filter_conditions, filter_params = _filter_conditions(cursor, query.filters)
            conditions += filter_conditions
            params += filter_params

        cursor.execute(
            "SELECT l.id, l.name, l.price, l.verification_status AS status, "
            "  (l.user_id = %s) AS is_mine, l.created_at, "
            "  l.user_id AS author_id, p.username, p.avatar_file_name, "
            "  EXISTS (SELECT 1 FROM listing_favorites f WHERE f.listing_id = l.id AND f.user_id = %s) AS is_favorite, "
            "  (SELECT i.file_name FROM listing_images i WHERE i.listing_id = l.id "
            "   ORDER BY i.position LIMIT 1) AS main_image "
            "FROM listings l JOIN users u ON u.id = l.user_id LEFT JOIN profiles p ON p.id = l.user_id "
            f"WHERE {' AND '.join(conditions)} "
            f"ORDER BY {_SORT[query.sort]} LIMIT %s OFFSET %s",
            (user_id, user_id, *params, limit + 1, offset),  # +1: czy jest następna strona
        )
        rows = cursor.fetchall()

    has_more = len(rows) > limit
    return {
        "items": [
            {
                "id": row["id"],
                "name": row["name"],
                "price": row["price"],
                "main_image": image_url(row["main_image"]),
                "status": row["status"],
                "is_mine": bool(row["is_mine"]),
                "is_favorite": bool(row["is_favorite"]) and not row["is_mine"],
                "created_at": row["created_at"],
                "author": pop_author(row),
            }
            for row in rows[:limit]
        ],
        "next_offset": offset + limit if has_more else None,
    }
