import json

import pytest

from conftest import error_code

CATEGORIES = "/api/admin/categories"
FILTERS = "/api/admin/filters"
SELECT = {"type": "select", "options": ["a", "b"]}
BOOKS, NOVELS, SHOES = 1, 9, 19  # Książki, Lektury, Obuwie


@pytest.fixture(autouse=True)
def _restore_catalog(sql):
    """Kategorie i filtry są danymi startowymi, których conftest nie odtwarza."""
    tables = ("categories", "filters", "category_filters")
    before = {table: sql(f"SELECT * FROM {table}") for table in tables}
    yield
    sql("DELETE FROM listings")
    for table in reversed(tables):
        sql(f"DELETE FROM {table}" + (" ORDER BY id DESC" if table == "categories" else ""))
    for table in tables:
        for row in before[table]:
            sql(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join(['%s'] * len(row))})", tuple(row.values()))


@pytest.fixture
def admin(make_user):
    return make_user("admin")


def new_filter(admin, name="Marka", definition=SELECT):
    return admin.post(FILTERS, json={"name": name, "definition": definition})


def new_category(admin, name="Muzyka", **data):
    return admin.post(CATEGORIES, json={"name": name, **data})


def values(sql):
    return {(r["listing_id"], r["filter_id"]): json.loads(r["value"]) for r in sql("SELECT * FROM listing_filters")}


def test_new_category_with_filter_is_usable(admin, user, image):
    filter_id = new_filter(admin).json()["id"]
    parent = new_category(admin, filter_ids=[filter_id]).json()
    child = new_category(admin, "Gitary", parent_id=parent["id"], filter_ids=[1]).json()
    assert (child["filter_ids"], child["inherited_filter_ids"], child["selectable"]) == ([1], [filter_id], True)

    tree = user.get("/api/listing/categories").json()
    node = next(c for c in tree if c["id"] == parent["id"])
    assert node["selectable"] is False and [f["id"] for f in node["children"][0]["filters"]] == [filter_id, 1]

    def add(category_id, value):
        return user.post("/api/listing", files=[("images", ("a.jpg", image()))], data={
            "name": "Gitara", "price": "1", "category_id": category_id, "filters": json.dumps({filter_id: value})})
    assert add(child["id"], "a").status_code == 201
    assert add(child["id"], "zly").status_code == 422
    assert add(parent["id"], "a").status_code == 422


def test_category_names(admin):
    assert new_category(admin).status_code == 201
    assert error_code(new_category(admin, "muzyka")) == "CATEGORY_EXISTS"  # także wśród głównych
    assert new_category(admin, "Muzyka", parent_id=BOOKS).status_code == 201
    assert new_category(admin, "  ").status_code == 422
    url = f"{CATEGORIES}/{NOVELS}"
    assert admin.patch(url, json={"name": "Powieści"}).json()["name"] == "Powieści"
    assert admin.patch(url, json={"name": "powieści"}).status_code == 200  # ta sama kategoria
    assert error_code(admin.patch(url, json={"name": "Podręczniki"})) == "CATEGORY_EXISTS"
    assert error_code(new_category(admin, "X", parent_id=999)) == "CATEGORY_NOT_FOUND"
    assert error_code(new_category(admin, "X", filter_ids=[999])) == "FILTER_NOT_FOUND"
    assert not [c for c in admin.get(CATEGORIES).json() if c["name"] == "X"]


def test_category_with_listings_is_protected(admin, user, make_listing):
    listing_id = make_listing(user, category_id=NOVELS)
    for response in (new_category(admin, "Dramaty", parent_id=NOVELS), admin.delete(f"{CATEGORIES}/{NOVELS}")):
        assert (response.status_code, error_code(response)) == (409, "CATEGORY_HAS_LISTINGS")
        assert response.json()["detail"]["listing_count"] == 1
    assert error_code(admin.delete(f"{CATEGORIES}/{BOOKS}")) == "CATEGORY_HAS_CHILDREN"
    assert user.delete(f"/api/listing/{listing_id}").status_code == 204
    assert admin.delete(f"{CATEGORIES}/{NOVELS}").status_code == 204
    assert admin.delete(f"{CATEGORIES}/{NOVELS}").status_code == 404


def test_unassigning_filter(admin, user, make_listing, sql):
    novel = make_listing(user, category_id=NOVELS, filters={1: "nowy"})
    shoes = make_listing(user, category_id=SHOES, filters={1: "nowy", 6: 40})
    url = f"{CATEGORIES}/{BOOKS}/filters"
    response = admin.put(url, json={"filter_ids": []})
    assert (error_code(response), response.json()["detail"]["listing_count"]) == ("FILTER_IN_USE", 1)
    assert len(values(sql)) == 3 and admin.get(CATEGORIES).json()[0]["filter_ids"] == [1]  # nic się nie zmieniło
    # Przypięty niżej nadal obowiązuje, więc odpięcie u góry niczego nie kasuje.
    assert admin.put(f"{CATEGORIES}/{NOVELS}/filters", json={"filter_ids": [1]}).status_code == 200
    assert admin.put(url, json={"filter_ids": []}).status_code == 200
    assert len(values(sql)) == 3
    assert admin.put(f"{CATEGORIES}/{NOVELS}/filters?force=true", json={"filter_ids": [2, 2]}).json()["filter_ids"] == [2]
    assert values(sql) == {(shoes, 1): "nowy", (shoes, 6): 40}
    assert user.get(f"/api/listing/{novel}").json()["filters"] == []


@pytest.mark.parametrize("definition", [
    SELECT, {"type": "boolean"}, {"type": "range"}, {"type": "range", "unit": "cm", "min": 0, "max": 10.5},
])
def test_filter_definitions(admin, definition):
    created = new_filter(admin, definition=definition)
    assert created.status_code == 201 and created.json()["definition"] == definition
    assert created.json() == admin.get(FILTERS).json()[-1]


@pytest.mark.parametrize("definition", [
    {}, {"type": "text"}, {"type": "select"}, {"type": "select", "options": []},
    {"type": "select", "options": ["a", " a "]}, {"type": "select", "options": [""]},
    {"type": "range", "min": 5, "max": 1}, {"type": "range", "min": 1e20}, {"type": "range", "min": "x"},
])
def test_invalid_filter_definitions(admin, definition):
    assert new_filter(admin, definition=definition).status_code == 422


def test_changing_filter(admin, user, make_listing, sql):
    kept = make_listing(user, category_id=NOVELS, filters={1: "nowy"})
    lost = make_listing(user, category_id=NOVELS, filters={1: "uszkodzony"})
    url = f"{FILTERS}/1"
    assert error_code(admin.patch(url, json={"name": "klasa"})) == "FILTER_EXISTS"
    more = {"type": "select", "options": ["nowy", "jak nowy", "używany", "uszkodzony", "na części"]}
    assert admin.patch(url, json={"definition": more}).status_code == 200
    less = {"name": "Kondycja", "definition": {"type": "select", "options": ["nowy"]}}
    response = admin.patch(url, json=less)
    assert (error_code(response), response.json()["detail"]["listing_count"]) == ("FILTER_IN_USE", 1)
    assert admin.get(FILTERS).json()[0]["name"] == "Stan"  # cała zmiana wycofana
    assert admin.patch(f"{url}?force=true", json=less).json()["name"] == "Kondycja"
    assert values(sql) == {(kept, 1): "nowy"} and lost


def test_deleting_filter(admin, user, make_listing, sql):
    make_listing(user, category_id=NOVELS, filters={1: "nowy"})
    assert error_code(admin.delete(f"{FILTERS}/1")) == "FILTER_IN_USE"
    assert admin.delete(f"{FILTERS}/1?force=true").status_code == 204
    assert values(sql) == {}
    assert error_code(admin.delete(f"{FILTERS}/1")) == "FILTER_NOT_FOUND"
    assert admin.delete(f"{FILTERS}/7").status_code == 204  # nieużywany: bez force
