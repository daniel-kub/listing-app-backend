import json

import pytest

import config
from conftest import error_code


def url(listing_id):
    return f"/api/listing/{listing_id}"


def filters(user, listing_id):
    return {f["filter_id"]: f["value"] for f in user.get(url(listing_id)).json()["filters"]}


def test_only_author_can_edit_and_delete(user, make_user, make_listing, sql):
    listing_id = make_listing(user)
    stranger = make_user("admin")
    for response in (stranger.patch(url(listing_id), json={"name": "Przejęte"}), stranger.delete(url(listing_id)),
                     user.patch(url("brak"), json={}), user.delete(url("brak")), user.get(url("brak"))):
        assert (response.status_code, error_code(response)) == (404, "LISTING_NOT_FOUND")
    assert sql("SELECT name FROM listings") == [{"name": "Ogłoszenie"}]


@pytest.mark.parametrize("status, visible", [
    ("accepted", 200), ("pending", 404), ("processing", 404), ("rejected", 404),
])
def test_details_visibility(user, make_user, make_listing, status, visible):
    author = make_user()
    listing_id = make_listing(author, status=status)
    assert author.get(url(listing_id)).json()["is_mine"] is True
    assert user.get(url(listing_id)).status_code == visible


def test_banned_author_is_hidden(user, make_user, make_listing, sql):
    author = make_user()
    listing_id = make_listing(author)
    sql("UPDATE users SET is_banned = 1 WHERE id = %s", (author.id,))
    assert user.get(url(listing_id)).status_code == 404


@pytest.mark.parametrize("mode, status", [(True, "pending"), (False, "accepted")])
def test_edit_resets_verification(user, make_listing, sql, monkeypatch, mode, status):
    monkeypatch.setattr(config, "AI_VERIFICATION_MODE", mode)
    listing_id = make_listing(user, status="rejected", attempts=3, description="stary")
    body = user.patch(url(listing_id), json={"price": "12.50"}).json()
    assert (float(body["price"]), body["name"], body["description"], body["status"]) == (12.5, "Ogłoszenie", "stary", status)
    assert sql("SELECT verification_attempts AS n FROM listings") == [{"n": 0}]


def test_empty_patch_changes_nothing(user, make_listing):
    listing_id = make_listing(user)
    assert user.patch(url(listing_id), json={}).json()["status"] == "accepted"


@pytest.mark.parametrize("value", [None, ""])
def test_clear_description(user, make_listing, value):
    listing_id = make_listing(user, description="opis")
    assert user.patch(url(listing_id), json={"description": value}).json()["description"] is None


@pytest.mark.parametrize("body", [{"name": None}, {"price": None}, {"category_id": None}, {"name": "ab"}, {"price": -1}])
def test_invalid_patch(user, make_listing, body):
    listing_id = make_listing(user)
    assert user.patch(url(listing_id), json=body).status_code == 422
    assert user.get(url(listing_id)).json()["status"] == "accepted"


@pytest.mark.xfail(strict=True, reason="BŁĄD: NaN w JSON-ie daje 500 zamiast 422 (FastAPI nie umie odesłać go w opisie błędu)")
def test_nan_in_json(user, make_listing):
    response = user.patch(url(make_listing(user)), content='{"price": NaN}', headers={"Content-Type": "application/json"})
    assert response.status_code == 422


def test_replace_and_clear_filters(user, make_listing):
    listing_id = make_listing(user, category_id=19, filters={1: "nowy", 6: 40})
    user.patch(url(listing_id), json={"filters": {"6": 41}})
    assert filters(user, listing_id) == {6: 41}
    listing_id = make_listing(user, category_id=19, filters={1: "nowy", 6: 40})
    user.patch(url(listing_id), json={"filters": None})
    assert filters(user, listing_id) == {}


def test_failed_patch_is_rolled_back(user, make_listing):
    listing_id = make_listing(user, category_id=19, filters={6: 40})
    response = user.patch(url(listing_id), json={"name": "Nowa nazwa", "filters": {"6": 1000}})
    assert (response.status_code, error_code(response)) == (422, "INVALID_FILTER_VALUE")
    details = user.get(url(listing_id)).json()
    assert (details["name"], details["status"]) == ("Ogłoszenie", "accepted")
    assert filters(user, listing_id) == {6: 40}


def test_category_change_drops_foreign_filters(user, make_listing):
    listing_id = make_listing(user, category_id=19, filters={1: "nowy", 6: 40})
    assert user.patch(url(listing_id), json={"category_id": 18}).status_code == 200
    assert filters(user, listing_id) == {1: "nowy"}
    response = user.patch(url(make_listing(user)), json={"category_id": 4})
    assert error_code(response) == "CATEGORY_NOT_LEAF"


def test_delete_removes_rows_and_files(user, image, sql, uploaded):
    listing_id = user.post(
        "/api/listing", data={"name": "Buty", "price": 1, "category_id": 19, "filters": json.dumps({"1": "nowy"})},
        files=[("images", ("a.jpg", image()))] * 2,
    ).json()["id"]
    assert len(uploaded("listings")) == 2
    assert user.delete(url(listing_id)).status_code == 204
    assert uploaded("listings") == set()
    for table in ("listings", "listing_images", "listing_filters"):
        assert sql(f"SELECT COUNT(*) AS n FROM {table}") == [{"n": 0}]
