import json

import pytest

from conftest import error_code


@pytest.fixture
def search(user):
    def get(**params):
        if "filters" in params and not isinstance(params["filters"], str):
            params["filters"] = json.dumps(params["filters"])
        return user.get("/api/listing", params=params)
    return get


@pytest.fixture
def names(search):
    def get(**params):
        response = search(**params)
        assert response.status_code == 200, response.text
        return "".join(item["name"][0] for item in response.json()["items"])
    return get


@pytest.fixture
def listings(user, make_user, make_listing, sql):
    other, banned = make_user(), make_user()
    sql("UPDATE users SET is_banned = 1 WHERE id = %s", (banned.id,))
    make_listing(other, "A Ołówek", price=10, category_id=8, description="ŻÓŁTY 100% ok", filters={1: "używany", 7: True})
    make_listing(other, "B buty", price=50, category_id=19, filters={1: "nowy", 6: 42})
    make_listing(other, "C buty", price="30.50", category_id=19, description="a_b", filters={1: "jak nowy", 6: 38.5})
    make_listing(user, "D moje", price=5, status="pending", filters={7: False})
    for status in ("pending", "processing", "rejected"):
        make_listing(other, "X ukryte", status=status)
    make_listing(banned, "X zbanowany")


@pytest.mark.parametrize("params, expected", [
    ({}, "DCBA"),
    ({"mine": True}, "D"),
    ({"mine": True, "price_min": 6}, ""),
    ({"q": "  "}, "DCBA"),
    ({"q": "buty"}, "CB"),
    ({"q": "olowek ZOLTY"}, "A"),
    ({"q": "OŁÓWEK"}, "A"),
    ({"q": "olowek buty"}, ""),
    ({"q": "100%"}, "A"), ({"q": "%"}, "A"), ({"q": "_"}, "C"), ({"q": "\\"}, ""), ({"q": "' OR 1=1 --"}, ""),
    ({"category_id": 1}, "DA"), ({"category_id": 19}, "CB"), ({"category_id": 5}, ""),
    ({"price_min": 10, "price_max": "30.50"}, "CA"),
    ({"sort": "price_asc"}, "DACB"), ({"sort": "price_desc"}, "BCAD"),
    ({"filters": {}}, "DCBA"),
    ({"filters": {1: "używany"}}, "A"),
    ({"filters": {1: ["nowy", "jak nowy"]}}, "CB"),
    ({"filters": {1: ["nowy", "jak nowy"], 6: {"min": 40}}}, "B"),
    ({"filters": {6: {"max": 40}}}, "C"), ({"filters": {6: 38.5}}, "C"),
    ({"filters": {7: True}}, "A"), ({"filters": {7: False}}, "D"),
    ({"q": "buty", "category_id": 4, "price_max": 40, "filters": {1: "jak nowy"}}, "C"),
])
def test_search(listings, names, params, expected):
    assert names(**params) == expected


@pytest.mark.parametrize("params, code", [
    ({"category_id": 9999}, "CATEGORY_NOT_FOUND"),
    ({"filters": {999: 1}}, "FILTER_NOT_FOUND"),
    ({"price_min": 5, "price_max": 1}, "INVALID_PRICE_RANGE"),
    *[({"filters": bad}, "INVALID_FILTER_VALUE") for bad in (
        {1: "zly"}, {1: []}, {1: None}, {1: [["nowy"]]}, {6: {}}, {6: {"min": 5, "max": 1}},
        {6: {"x": 1}}, {6: 10 ** 400}, {6: True}, {7: "true"}, {7: 1},
    )],
])
def test_search_errors(search, params, code):
    response = search(**params)
    assert (response.status_code, error_code(response)) == (422, code)


@pytest.mark.parametrize("params", [
    {"sort": "price; DROP TABLE users"}, {"limit": 0}, {"limit": 101}, {"offset": -1},
    {"filters": "{zle"}, {"q": "x" * 101}, {"price_min": -1},
])
def test_invalid_params(search, params):
    assert search(**params).status_code == 422


def test_pagination(search, user, make_listing, sql):
    ids = {make_listing(user) for _ in range(7)}
    sql("UPDATE listings SET created_at = '2026-01-01'")  # remis: kolejność musi być stała
    seen, offset = [], 0
    while offset is not None:
        page = search(limit=3, offset=offset).json()
        seen += [item["id"] for item in page["items"]]
        offset = page["next_offset"]
    assert len(seen) == 7 and set(seen) == ids


def test_item_shape(search, user, make_user, make_listing, sql):
    listing_id = make_listing(make_user())
    for name, position in (("drugie.webp", 1), ("glowne.webp", 0)):
        sql("INSERT INTO listing_images (listing_id, file_name, position) VALUES (%s, %s, %s)", (listing_id, name, position))
    [item] = search().json()["items"]
    assert item.keys() == {"id", "name", "price", "main_image", "status", "is_mine", "is_favorite", "created_at", "author"}
    assert item["main_image"] == "/media/listings/glowne.webp" and item["is_mine"] is False
