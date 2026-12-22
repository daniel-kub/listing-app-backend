"""Kategorie i filtry z panelu (`/api/admin/categories`, `/api/admin/filters`).

Pilnowane zasady: ogłoszenia są tylko w kategoriach bez podkategorii, a wartości filtrów
w ogłoszeniach pasują do definicji i kategorii. Zmiana, która skasowałaby wartości filtrów
w ogłoszeniach, zwraca 409 `FILTER_IN_USE` i wymaga powtórzenia z `force=true`.
"""
import json
from typing import Annotated, Literal

from fastapi import HTTPException, status  # type: ignore
from pydantic import BaseModel, Field, StringConstraints, field_validator, model_validator  # type: ignore

import db
from listing.create import _is_number, _valid_filter_value
from listing.manage import _load_json

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
FilterIds = Annotated[list[int], Field(max_length=100)]


class SelectDefinition(BaseModel):
    type: Literal["select"]
    options: list[Name] = Field(min_length=1, max_length=200)

    @field_validator("options")
    @classmethod
    def _unique(cls, value):
        if len(set(value)) != len(value):
            raise ValueError("Opcje nie mogą się powtarzać")
        return value


class RangeDefinition(BaseModel):
    type: Literal["range"]
    unit: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20)] | None = None
    min: int | float | None = None
    max: int | float | None = None

    @model_validator(mode="after")
    def _bounds(self):
        if not all(value is None or _is_number(value) for value in (self.min, self.max)):
            raise ValueError("min i max muszą być zwykłymi liczbami")
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError("min nie może być większe niż max")
        return self


class BooleanDefinition(BaseModel):
    type: Literal["boolean"]


Definition = Annotated[SelectDefinition | RangeDefinition | BooleanDefinition, Field(discriminator="type")]


class CreateCategoryData(BaseModel):
    name: Name
    parent_id: int | None = Field(default=None, gt=0)
    filter_ids: FilterIds = []  # własne; odziedziczonych po nadrzędnych nie trzeba podawać


class RenameData(BaseModel):
    name: Name


class CategoryFiltersData(BaseModel):
    filter_ids: FilterIds


class CreateFilterData(BaseModel):
    name: Name
    definition: Definition


class UpdateFilterData(BaseModel):
    name: Name | None = None
    definition: Definition | None = None


def _error(http_status: int, code: str, message: str, **extra):
    return HTTPException(status_code=http_status, detail={"code": code, "message": message, **extra})


def _conflict(code: str, message: str, **extra):
    return _error(status.HTTP_409_CONFLICT, code, message, **extra)


def _lock_catalog(cursor):
    """Zmiany katalogu idą pojedynczo; to małe tabele, edytowane rzadko i tylko przez adminów."""
    cursor.execute("SELECT id FROM categories ORDER BY id FOR UPDATE")
    cursor.fetchall()
    cursor.execute("SELECT id FROM filters ORDER BY id FOR UPDATE")
    cursor.fetchall()


def _dump(definition: BaseModel) -> str:
    return json.dumps(definition.model_dump(exclude_none=True), ensure_ascii=False)


# --- kategorie ---

def _categories(cursor) -> list[dict]:
    cursor.execute(
        "SELECT c.id, c.name, c.parent_id, "
        "(SELECT COUNT(*) FROM listings l WHERE l.category_id = c.id) AS listing_count "
        "FROM categories c ORDER BY c.id"
    )
    categories = cursor.fetchall()
    cursor.execute("SELECT category_id, filter_id FROM category_filters ORDER BY filter_id")
    own: dict[int, list[int]] = {}
    for row in cursor.fetchall():
        own.setdefault(row["category_id"], []).append(row["filter_id"])
    by_id = {c["id"]: c for c in categories}
    parents = {c["parent_id"] for c in categories}
    for category in categories:
        category["filter_ids"] = own.get(category["id"], [])
        inherited, parent = set(), by_id.get(category["parent_id"])
        while parent is not None:
            inherited.update(own.get(parent["id"], []))
            parent = by_id.get(parent["parent_id"])
        category["inherited_filter_ids"] = sorted(inherited)
        category["selectable"] = category["id"] not in parents
    return categories


def list_categories():
    with db.cursor(dictionary=True) as cursor:
        return _categories(cursor)


def _category(cursor, category_id: int) -> dict:
    category = next((c for c in _categories(cursor) if c["id"] == category_id), None)
    if category is None:
        raise _error(status.HTTP_404_NOT_FOUND, "CATEGORY_NOT_FOUND", "Nie znaleziono kategorii.")
    return category


def _check_category_name(cursor, name: str, parent_id: int | None, except_id: int | None = None):
    # Klucz unikalny nie obejmuje kategorii głównych (NULL w parent_id), stąd `<=>`.
    cursor.execute(
        "SELECT 1 FROM categories WHERE name = %s AND parent_id <=> %s AND NOT (id <=> %s)",
        (name, parent_id, except_id),
    )
    if cursor.fetchone() is not None:
        raise _conflict("CATEGORY_EXISTS", "Kategoria o tej nazwie już istnieje w tym miejscu.")


def _assign_filters(cursor, category_id: int, filter_ids: list[int]):
    filter_ids = list(dict.fromkeys(filter_ids))
    cursor.execute("SELECT id FROM filters")
    known = {row["id"] for row in cursor.fetchall()}
    for filter_id in filter_ids:
        if filter_id not in known:
            raise _error(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "FILTER_NOT_FOUND", "Wybrany filtr nie istnieje.",
                filter_id=filter_id,
            )
    cursor.execute("DELETE FROM category_filters WHERE category_id = %s", (category_id,))
    if filter_ids:
        cursor.executemany(
            "INSERT INTO category_filters (category_id, filter_id) VALUES (%s, %s)",
            [(category_id, filter_id) for filter_id in filter_ids],
        )


def create_category(data: CreateCategoryData):
    with db.cursor(transaction=True, dictionary=True) as cursor:
        _lock_catalog(cursor)
        if data.parent_id is not None:
            parent = _category(cursor, data.parent_id)
            if parent["listing_count"]:
                raise _conflict(
                    "CATEGORY_HAS_LISTINGS",
                    "W tej kategorii są ogłoszenia, więc nie można dodać do niej podkategorii.",
                    listing_count=parent["listing_count"],
                )
        _check_category_name(cursor, data.name, data.parent_id)
        cursor.execute("INSERT INTO categories (name, parent_id) VALUES (%s, %s)", (data.name, data.parent_id))
        category_id = cursor.lastrowid
        _assign_filters(cursor, category_id, data.filter_ids)
        return _category(cursor, category_id)


def rename_category(category_id: int, data: RenameData):
    with db.cursor(transaction=True, dictionary=True) as cursor:
        _lock_catalog(cursor)
        category = _category(cursor, category_id)
        _check_category_name(cursor, data.name, category["parent_id"], category_id)
        cursor.execute("UPDATE categories SET name = %s WHERE id = %s", (data.name, category_id))
        return _category(cursor, category_id)


def delete_category(category_id: int):
    with db.cursor(transaction=True, dictionary=True) as cursor:
        _lock_catalog(cursor)
        category = _category(cursor, category_id)
        if not category["selectable"]:
            raise _conflict("CATEGORY_HAS_CHILDREN", "Najpierw usuń podkategorie.")
        if category["listing_count"]:
            raise _conflict(
                "CATEGORY_HAS_LISTINGS", "W tej kategorii są ogłoszenia, więc nie można jej usunąć.",
                listing_count=category["listing_count"],
            )
        cursor.execute("DELETE FROM categories WHERE id = %s", (category_id,))


def _delete_values(cursor, values: list[tuple[str, int]], force: bool):
    """Kasuje wartości filtrów (id ogłoszenia, id filtra) albo bez `force` zgłasza, ile ogłoszeń to dotknie."""
    if not values:
        return
    if not force:
        count = len({listing_id for listing_id, _ in values})
        raise _conflict(
            "FILTER_IN_USE",
            f"Ta zmiana usunie wartości filtrów z ogłoszeń (liczba ogłoszeń: {count}). Potwierdź, aby kontynuować.",
            listing_count=count,
        )
    cursor.executemany("DELETE FROM listing_filters WHERE listing_id = %s AND filter_id = %s", values)


def set_category_filters(category_id: int, data: CategoryFiltersData, force: bool):
    with db.cursor(transaction=True, dictionary=True) as cursor:
        _lock_catalog(cursor)
        removed = set(_category(cursor, category_id)["filter_ids"]) - set(data.filter_ids)
        _assign_filters(cursor, category_id, data.filter_ids)
        if removed:
            # Filtr mógł zostać odziedziczony albo przypięty niżej, więc liczy się stan po zmianie.
            allowed = {c["id"]: {*c["filter_ids"], *c["inherited_filter_ids"]} for c in _categories(cursor)}
            cursor.execute(
                "SELECT lf.listing_id, lf.filter_id, l.category_id FROM listing_filters lf "
                f"JOIN listings l ON l.id = lf.listing_id WHERE lf.filter_id IN ({', '.join(['%s'] * len(removed))})",
                tuple(removed),
            )
            _delete_values(
                cursor,
                [(r["listing_id"], r["filter_id"]) for r in cursor.fetchall()
                 if r["filter_id"] not in allowed[r["category_id"]]],
                force,
            )
        return _category(cursor, category_id)


# --- filtry ---

def _filters(cursor) -> list[dict]:
    cursor.execute(
        "SELECT f.id, f.name, f.definition, "
        "(SELECT COUNT(*) FROM listing_filters lf WHERE lf.filter_id = f.id) AS listing_count "
        "FROM filters f ORDER BY f.id"
    )
    filters = cursor.fetchall()
    cursor.execute("SELECT category_id, filter_id FROM category_filters ORDER BY category_id")
    categories: dict[int, list[int]] = {}
    for row in cursor.fetchall():
        categories.setdefault(row["filter_id"], []).append(row["category_id"])
    return [
        {**f, "definition": _load_json(f["definition"]), "category_ids": categories.get(f["id"], [])} for f in filters
    ]


def list_filters():
    with db.cursor(dictionary=True) as cursor:
        return _filters(cursor)


def _filter(cursor, filter_id: int) -> dict:
    filter_ = next((f for f in _filters(cursor) if f["id"] == filter_id), None)
    if filter_ is None:
        raise _error(status.HTTP_404_NOT_FOUND, "FILTER_NOT_FOUND", "Nie znaleziono filtra.")
    return filter_


def _check_filter_name(cursor, name: str, except_id: int | None = None):
    cursor.execute("SELECT 1 FROM filters WHERE name = %s AND NOT (id <=> %s)", (name, except_id))
    if cursor.fetchone() is not None:
        raise _conflict("FILTER_EXISTS", "Filtr o tej nazwie już istnieje.")


def create_filter(data: CreateFilterData):
    with db.cursor(transaction=True, dictionary=True) as cursor:
        _lock_catalog(cursor)
        _check_filter_name(cursor, data.name)
        cursor.execute("INSERT INTO filters (name, definition) VALUES (%s, %s)", (data.name, _dump(data.definition)))
        return _filter(cursor, cursor.lastrowid)


def update_filter(filter_id: int, data: UpdateFilterData, force: bool):
    with db.cursor(transaction=True, dictionary=True) as cursor:
        _lock_catalog(cursor)
        _filter(cursor, filter_id)
        if data.name is not None:
            _check_filter_name(cursor, data.name, filter_id)
            cursor.execute("UPDATE filters SET name = %s WHERE id = %s", (data.name, filter_id))
        if data.definition is not None:
            definition = data.definition.model_dump(exclude_none=True)
            cursor.execute("SELECT listing_id, value FROM listing_filters WHERE filter_id = %s", (filter_id,))
            _delete_values(
                cursor,
                [(r["listing_id"], filter_id) for r in cursor.fetchall()
                 if not _valid_filter_value(definition, _load_json(r["value"]))],
                force,
            )
            cursor.execute("UPDATE filters SET definition = %s WHERE id = %s", (_dump(data.definition), filter_id))
        return _filter(cursor, filter_id)


def delete_filter(filter_id: int, force: bool):
    with db.cursor(transaction=True, dictionary=True) as cursor:
        _lock_catalog(cursor)
        _filter(cursor, filter_id)
        cursor.execute("SELECT listing_id FROM listing_filters WHERE filter_id = %s", (filter_id,))
        _delete_values(cursor, [(r["listing_id"], filter_id) for r in cursor.fetchall()], force)
        cursor.execute("DELETE FROM filters WHERE id = %s", (filter_id,))
