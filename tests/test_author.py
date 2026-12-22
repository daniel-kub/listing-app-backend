import pytest


@pytest.fixture
def author(make_user, sql):
    author = make_user()
    sql("INSERT INTO profiles (id, username, first_name, last_name, class_id, avatar_file_name) "
        "VALUES (%s, 'jan', 'Sekretne', 'Nazwisko', 1, 'a.webp')", (author.id,))
    return author


def test_author_in_list_and_details(user, author, make_listing):
    listing_id = make_listing(author)
    expected = {"id": author.id, "username": "jan", "avatar_url": "/media/avatars/a.webp"}
    [item] = user.get("/api/listing").json()["items"]
    details = user.get(f"/api/listing/{listing_id}").json()
    assert item["author"] == details["author"] == expected
    assert not {"author_id", "username", "avatar_file_name"} & details.keys()


def test_public_profile_fields(user, author):
    profile = user.get(f"/api/user/{author.id}").json()
    assert profile.pop("created_at")
    assert profile == {"id": author.id, "username": "jan", "class_name": "1A", "avatar_url": "/media/avatars/a.webp",
                       "is_blocked": False}


def test_listings_of_one_user(user, author, make_listing, sql):
    rower = make_listing(author, "Rower")
    book = make_listing(author, "Książka")
    hidden = make_listing(author, "Ukryte", status="pending")
    make_listing(user, "Rower")

    def ids(viewer, **params):
        response = viewer.get("/api/listing", params={"user_id": author.id, **params})
        assert response.status_code == 200
        return [item["id"] for item in response.json()["items"]]

    assert ids(user) == [book, rower]
    assert ids(user, q="rower") == [rower]
    assert ids(user, mine=True) == []
    assert ids(author) == [hidden, book, rower]
    assert ids(user, user_id="brak") == []
    sql("UPDATE users SET is_banned = 1 WHERE id = %s", (author.id,))
    assert ids(user) == []
