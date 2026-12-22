"""Polubione ogłoszenia (`listing_favorites`). Listę zwraca `GET /api/listing?favorites=true`."""
from fastapi import HTTPException, status  # type: ignore

import db
from listing.manage import _not_found


def add_favorite(user_id: str, listing_id: str):
    """Ponowne polubienie nic nie zmienia. Polubić można tylko cudze ogłoszenie, które się widzi."""
    with db.cursor(transaction=True) as cursor:
        # FOR SHARE: ogłoszenie nie zniknie między sprawdzeniem a zapisem.
        cursor.execute(
            "SELECT l.user_id FROM listings l JOIN users u ON u.id = l.user_id "
            "WHERE l.id = %s AND ((l.verification_status = 'accepted' AND u.is_banned = 0) OR l.user_id = %s) "
            "FOR SHARE OF l",
            (listing_id, user_id),
        )
        row = cursor.fetchone()
        if row is None:
            raise _not_found()
        if row[0] == user_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "OWN_LISTING", "message": "Nie możesz dodać własnego ogłoszenia do ulubionych."},
            )
        cursor.execute(
            "INSERT INTO listing_favorites (user_id, listing_id) VALUES (%s, %s) "
            "ON DUPLICATE KEY UPDATE listing_id = listing_favorites.listing_id",
            (user_id, listing_id),
        )


def remove_favorite(user_id: str, listing_id: str):
    with db.cursor() as cursor:
        cursor.execute(
            "DELETE FROM listing_favorites WHERE user_id = %s AND listing_id = %s", (user_id, listing_id)
        )
