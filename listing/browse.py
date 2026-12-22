import db
from listing.images import image_url

MAX_PAGE_SIZE = 100


def list_listings(user_id: str, limit: int, offset: int, mine: bool = False):
    """Lista ogłoszeń od najnowszych: zaakceptowane innych użytkowników (niezbanowanych)
    oraz wszystkie własne, w każdym stanie weryfikacji — żeby autor widział, co czeka.
    `mine=True` zwraca tylko własne (ekran „Moje ogłoszenia”).
    """
    visibility = (
        "l.user_id = %s" if mine
        else "(l.verification_status = 'accepted' AND u.is_banned = 0) OR l.user_id = %s"
    )
    with db.cursor(dictionary=True) as cursor:
        cursor.execute(
            "SELECT l.id, l.name, l.price, l.verification_status AS status, "
            "  (l.user_id = %s) AS is_mine, l.created_at, "
            "  (SELECT i.file_name FROM listing_images i WHERE i.listing_id = l.id "
            "   ORDER BY i.position LIMIT 1) AS main_image "
            "FROM listings l JOIN users u ON u.id = l.user_id "
            f"WHERE {visibility} "
            "ORDER BY l.created_at DESC, l.id DESC LIMIT %s OFFSET %s",
            (user_id, user_id, limit + 1, offset),  # +1: czy jest następna strona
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
                "created_at": row["created_at"],
            }
            for row in rows[:limit]
        ],
        "next_offset": offset + limit if has_more else None,
    }
