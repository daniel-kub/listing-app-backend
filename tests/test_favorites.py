from concurrent.futures import ThreadPoolExecutor

import pytest

from conftest import error_code


def url(listing_id):
    return f"/api/listing/{listing_id}/favorite"


def favorites(user, **params):
    return [i["id"] for i in user.get("/api/listing", params={"favorites": True, **params}).json()["items"]]


def test_add_and_remove(user, make_user, make_listing):
    author = make_user()
    liked, other = make_listing(author, "Lubiane"), make_listing(author, "Inne")
    for _ in range(2):
        assert user.put(url(liked)).status_code == 204
    assert favorites(user) == [liked]
    assert favorites(author) == []  # polubienia są prywatne
    flags = {i["id"]: i["is_favorite"] for i in user.get("/api/listing").json()["items"]}
    assert flags == {liked: True, other: False}
    assert user.get(f"/api/listing/{liked}").json()["is_favorite"] is True
    assert author.get(f"/api/listing/{liked}").json()["is_favorite"] is False

    assert author.delete(url(liked)).status_code == 204  # nie usuwa cudzego polubienia
    assert favorites(user) == [liked]
    for _ in range(2):
        assert user.delete(url(liked)).status_code == 204
    assert favorites(user) == []


def test_combines_with_search(user, make_user, make_listing):
    author = make_user()
    ids = [make_listing(author, name, price=price) for name, price in (("Buty", 10), ("Buty", 50), ("Lampa", 5))]
    for listing_id in ids:
        user.put(url(listing_id))
    assert favorites(user, q="buty", price_max=20) == [ids[0]]
    assert favorites(user, sort="price_asc") == [ids[2], ids[0], ids[1]]


@pytest.mark.parametrize("status", ["pending", "processing", "rejected"])
def test_hidden_listing(user, make_user, make_listing, status):
    response = user.put(url(make_listing(make_user(), status=status)))
    assert (response.status_code, error_code(response)) == (404, "LISTING_NOT_FOUND")
    assert user.put(url("brak")).status_code == 404


def test_favorite_disappears_while_listing_is_hidden(user, make_user, make_listing, sql):
    author = make_user()
    listing_id = make_listing(author)
    user.put(url(listing_id))
    author.patch(f"/api/listing/{listing_id}", json={"price": 1})  # wraca do weryfikacji
    assert favorites(user) == []
    sql("UPDATE listings SET verification_status = 'accepted'")
    assert favorites(user) == [listing_id]


def test_deleting_listing_removes_favorites(user, make_user, make_listing, sql):
    author = make_user()
    listing_id = make_listing(author)
    user.put(url(listing_id))
    assert author.delete(f"/api/listing/{listing_id}").status_code == 204
    assert sql("SELECT * FROM listing_favorites") == []


def test_parallel_likes(user, make_user, make_listing, sql):
    listing_id = make_listing(make_user())
    with ThreadPoolExecutor(4) as pool:
        assert set(pool.map(lambda _: user.put(url(listing_id)).status_code, range(8))) == {204}
    assert len(sql("SELECT * FROM listing_favorites")) == 1


def test_own_listing_cannot_be_liked(user, make_user, make_listing, sql):
    own, other = make_listing(user), make_listing(make_user())
    for listing_id in (own, make_listing(user, status="pending")):
        response = user.put(url(listing_id))
        assert (response.status_code, error_code(response)) == (409, "OWN_LISTING")
    # Stare polubienie własnego ogłoszenia, sprzed blokady.
    sql("INSERT INTO listing_favorites (user_id, listing_id) VALUES (%s, %s)", (user.id, own))
    user.put(url(other))
    assert favorites(user) == [other]
    assert user.get(f"/api/listing/{own}").json()["is_favorite"] is False
    assert {i["id"]: i["is_favorite"] for i in user.get("/api/listing").json()["items"]}[own] is False
    assert user.delete(url(own)).status_code == 204
