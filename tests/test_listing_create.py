import io
import json

import pytest
from PIL import Image

import config
from conftest import error_code
from listing.create import CreateListingForm, create_listing

SHOES, TEXTBOOKS, NOVELS = 19, 8, 9


@pytest.fixture
def create(user, image):
    def post(images=None, filters=None, **fields):
        data = {"name": "Buty zimowe", "price": "49.99", "category_id": SHOES, **fields}
        if filters is not None:
            data["filters"] = filters if isinstance(filters, str) else json.dumps(filters)
        images = [image()] if images is None else images
        return user.post("/api/listing", data=data, files=[("images", ("a.jpg", i)) for i in images])
    return post


def test_create(create, user, client, sql, uploaded, image):
    response = create([image(), image(fmt="PNG"), image(fmt="WEBP")], {"1": "nowy", "6": 42.5}, description="  Opis  ")
    assert response.status_code == 201, response.text
    details = user.get(f"/api/listing/{response.json()['id']}").json()
    assert (details["name"], float(details["price"]), details["description"]) == ("Buty zimowe", 49.99, "Opis")
    assert details["filters"] == [{"filter_id": 1, "value": "nowy"}, {"filter_id": 6, "value": 42.5}]
    assert [i["position"] for i in details["images"]] == [0, 1, 2]
    assert all(client.get(i["url"]).status_code == 200 for i in details["images"])
    assert len(uploaded("listings")) == 3


@pytest.mark.parametrize("mode, status", [(True, "pending"), (False, "accepted")])
def test_verification_mode(create, monkeypatch, mode, status):
    monkeypatch.setattr(config, "AI_VERIFICATION_MODE", mode)
    assert create().json()["verification_status"] == status


@pytest.mark.parametrize("fields, code", [
    ({"category_id": 9999}, "CATEGORY_NOT_FOUND"),
    ({"category_id": 1}, "CATEGORY_NOT_LEAF"),
    ({"filters": {"2": "1"}}, "FILTER_NOT_ALLOWED"),
    ({"filters": {"999": "1"}}, "FILTER_NOT_ALLOWED"),
    ({"filters": {"1": "zly"}}, "INVALID_FILTER_VALUE"),
    ({"filters": {"1": ["nowy"]}}, "INVALID_FILTER_VALUE"),
    ({"filters": {"6": 19}}, "INVALID_FILTER_VALUE"),
    ({"filters": {"6": "42"}}, "INVALID_FILTER_VALUE"),
    ({"filters": {"6": True}}, "INVALID_FILTER_VALUE"),
    ({"filters": '{"6": NaN}'}, "INVALID_FILTER_VALUE"),
    ({"category_id": TEXTBOOKS, "filters": {"7": "true"}}, "INVALID_FILTER_VALUE"),
    ({"images": []}, "INVALID_IMAGE_COUNT"),
])
def test_business_errors(create, sql, uploaded, fields, code):
    response = create(**fields)
    assert (response.status_code, error_code(response)) == (422, code)
    assert sql("SELECT id FROM listings") == [] and uploaded("listings") == set()


@pytest.mark.parametrize("fields", [
    {"name": "ab"}, {"name": "x" * 201}, {"price": "-1"}, {"price": "1.999"}, {"price": "NaN"},
    {"price": "99999999999"}, {"description": "x" * 5001}, {"filters": "{zle"}, {"filters": "[1]"},
])
def test_invalid_fields(create, fields):
    assert create(**fields).status_code == 422


def test_inherited_filters(create):
    assert create(category_id=TEXTBOOKS, filters={"1": "nowy", "3": "fizyka", "7": True}).status_code == 201


def test_image_limits(create, image, uploaded):
    small = image()
    assert create([small] * 10).status_code == 201
    before = uploaded("listings")
    for images, status, code in [
        ([small] * 11, 422, "INVALID_IMAGE_COUNT"),
        ([small, b"smieci"], 422, "INVALID_IMAGE"),
        ([small, image(fmt="GIF")], 422, "INVALID_IMAGE"),
        ([small, small[:200]], 422, "INVALID_IMAGE"),
        ([small, b"x" * (10 * 1024 * 1024 + 1)], 413, "IMAGE_TOO_LARGE"),
        ([small, image(8000, 7000, "PNG", "1")], 422, "IMAGE_TOO_LARGE"),
    ]:
        response = create(images)
        assert (response.status_code, error_code(response)) == (status, code)
        if code != "INVALID_IMAGE_COUNT":
            assert response.json()["detail"]["index"] == 1
    assert uploaded("listings") == before


def test_image_is_rotated_shrunk_and_stripped(create, client, user, image):
    exif = Image.Exif()
    exif[0x0112] = 6                                 # obrót o 90°
    exif.get_ifd(0x8825)[1] = "N"                    # GPS
    exif[0x010F] = "Producent"
    listing_id = create([image(4000, 1000, exif=exif)]).json()["id"]
    [stored] = user.get(f"/api/listing/{listing_id}").json()["images"]
    result = Image.open(io.BytesIO(client.get(stored["url"]).content))
    assert (result.format, result.size) == ("WEBP", (480, 1920))
    assert not result.getexif() and "exif" not in result.info


def test_transparency_is_kept(create, client, user, image):
    listing_id = create([image(fmt="PNG", mode="RGBA")]).json()["id"]
    [stored] = user.get(f"/api/listing/{listing_id}").json()["images"]
    assert Image.open(io.BytesIO(client.get(stored["url"]).content)).mode == "RGBA"


def test_files_are_removed_when_database_fails(image, uploaded):
    from fastapi import UploadFile
    from mysql.connector.errors import IntegrityError

    form = CreateListingForm(name="Test", price="1", category_id=NOVELS)
    with pytest.raises(IntegrityError):  # autor nie istnieje
        create_listing("brak", form, [UploadFile(io.BytesIO(image()))])
    assert uploaded("listings") == set()


def test_category_tree(user):
    roots = user.get("/api/listing/categories").json()
    assert [root["id"] for root in roots] == [1, 2, 3, 4, 5, 6, 7]
    books = roots[0]
    assert books["selectable"] is False
    [textbooks] = [c for c in books["children"] if c["id"] == TEXTBOOKS]
    assert textbooks["selectable"] is True
    assert {f["id"] for f in textbooks["filters"]} == {1, 2, 3, 4, 7}
    assert textbooks["filters"][0]["definition"]["type"] == "select"


def test_partial_save_is_cleaned_up(uploaded):
    from listing.images import save_images

    with pytest.raises(TypeError):
        save_images([b"pierwszy", None])  # drugi plik nie daje się zapisać
    assert uploaded("listings") == set()
