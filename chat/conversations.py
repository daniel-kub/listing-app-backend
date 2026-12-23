"""Rozmowy o ogłoszeniach i wiadomości (`/api/chat`).

Rozmowę widzą tylko jej dwie strony; cudza albo nieistniejąca to 404 `CONVERSATION_NOT_FOUND`.
"""
import uuid
from typing import Annotated

from fastapi import HTTPException, UploadFile, status  # type: ignore
from mysql.connector.errors import IntegrityError  # type: ignore
from pydantic import BaseModel, Field, StringConstraints, model_validator  # type: ignore

import db
from auth.rate_limit import SlidingWindowLimiter
from chat.hub import publish
from chat.images import discard_image, store_image
from listing.images import image_url
from listing.manage import _not_found as _listing_not_found
from push.fcm import notify_message
from user.avatar import avatar_url

MAX_PAGE_SIZE = 100

_message_limiter = SlidingWindowLimiter(limit=30, window_seconds=60)
# Nowe rozmowy osobno i ostrzej: chroni przed rozsyłaniem spamu do wszystkich autorów.
_conversation_limiter = SlidingWindowLimiter(limit=20, window_seconds=60 * 60)
# Zdjęcia zajmują dysk i procesor, więc mają dodatkowy limit.
_image_limiter = SlidingWindowLimiter(limit=100, window_seconds=60 * 60)

_MESSAGES = (
    "SELECT m.*, i.file_name AS image_file_name, i.width AS image_width, i.height AS image_height "
    "FROM messages m LEFT JOIN message_images i ON i.message_id = m.id "
)


class NewMessage(BaseModel):
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    client_id: uuid.UUID | None = None


class StartConversation(NewMessage):
    listing_id: str


class ImageMessage(BaseModel):
    """Pola formularza obok pliku `image`; podpis jest opcjonalny."""
    body: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] = ""
    client_id: uuid.UUID | None = None


class StartImageConversation(ImageMessage):
    listing_id: str


class ReadData(BaseModel):
    message_id: int = Field(gt=0, lt=2**63)


class ConversationQuery(BaseModel):
    limit: int = Field(default=20, ge=1, le=MAX_PAGE_SIZE)
    offset: int = Field(default=0, ge=0, le=1_000_000)
    listing_id: str | None = None  # np. czy pisałem już w sprawie tego ogłoszenia


class MessageQuery(BaseModel):
    limit: int = Field(default=50, ge=1, le=MAX_PAGE_SIZE)
    before: int | None = Field(default=None, gt=0, lt=2**63)  # starsze (przewijanie w górę)
    after: int | None = Field(default=None, ge=0, lt=2**63)   # nowsze (po ponownym połączeniu)

    @model_validator(mode="after")
    def _one_direction(self):
        if self.before is not None and self.after is not None:
            raise ValueError("Podaj before albo after, nie oba")
        return self


def _error(http_status: int, code: str, message: str, headers: dict | None = None):
    return HTTPException(status_code=http_status, detail={"code": code, "message": message}, headers=headers)


def _not_found():
    return _error(status.HTTP_404_NOT_FOUND, "CONVERSATION_NOT_FOUND", "Nie znaleziono rozmowy.")


def _check_limit(limiter: SlidingWindowLimiter, user_id: str):
    retry_after = limiter.retry_after(user_id)
    if retry_after:
        raise _error(
            status.HTTP_429_TOO_MANY_REQUESTS, "TOO_MANY_MESSAGES",
            "Wysyłasz zbyt wiele wiadomości. Spróbuj ponownie później.", {"Retry-After": str(retry_after)},
        )
    limiter.hit(user_id)


def message_image_data(row: dict, url: str) -> dict | None:
    if row["image_file_name"] is None:
        return None
    return {"url": url, "width": row["image_width"], "height": row["image_height"]}


def _message(row: dict, user_id: str) -> dict:
    return {
        "id": row["id"],
        "conversation_id": row["conversation_id"],
        "client_id": row["client_id"],
        "body": row["body"],
        "image": message_image_data(row, f"/api/chat/{row['conversation_id']}/messages/{row['id']}/image"),
        "is_mine": row["sender_id"] == user_id,
        "created_at": row["created_at"],
    }


def _lock(cursor, conversation_id: str, user_id: str) -> dict:
    """Blokuje rozmowę. Musi być pierwszym zapytaniem transakcji: dopiero kolejne odczyty
    widzą wtedy wszystko, co zatwierdził poprzedni posiadacz blokady."""
    cursor.execute(
        "SELECT * FROM conversations WHERE id = %s AND (buyer_id = %s OR seller_id = %s) FOR UPDATE",
        (conversation_id, user_id, user_id),
    )
    row = cursor.fetchone()
    if row is None:
        raise _not_found()
    row["me"], row["other"] = ("buyer", "seller") if row["buyer_id"] == user_id else ("seller", "buyer")
    return row


def _conversations(user_id: str, condition: str, params: tuple, limit: int, offset: int = 0) -> list[dict]:
    with db.cursor(dictionary=True) as cursor:
        cursor.execute(
            "SELECT c.id, c.listing_id, c.listing_name, c.created_at, (c.buyer_id = %s) AS is_buyer, "
            "  IF(c.buyer_id = %s, c.buyer_last_read_id, c.seller_last_read_id) AS my_last_read_id, "
            "  IF(c.buyer_id = %s, c.seller_last_read_id, c.buyer_last_read_id) AS other_last_read_id, "
            "  o.id AS other_id, p.username, p.avatar_file_name, (o.is_active = 1 AND o.is_banned = 0) AS other_active, "
            "  EXISTS (SELECT 1 FROM user_blocks b WHERE b.blocker_id = %s AND b.blocked_id = o.id) AS blocked_by_me, "
            "  EXISTS (SELECT 1 FROM user_blocks b WHERE b.blocker_id = o.id AND b.blocked_id = %s) AS blocked_me, "
            "  l.name AS current_name, l.price, "
            "  (l.id IS NOT NULL AND (l.user_id = %s OR (l.verification_status = 'accepted' AND o.is_banned = 0))) "
            "    AS listing_available, "
            "  (SELECT i.file_name FROM listing_images i WHERE i.listing_id = l.id ORDER BY i.position LIMIT 1) "
            "    AS main_image, "
            "  (SELECT COUNT(*) FROM messages u WHERE u.conversation_id = c.id AND u.sender_id <> %s "
            "    AND u.id > IF(c.buyer_id = %s, c.buyer_last_read_id, c.seller_last_read_id)) AS unread_count, "
            "  m.id AS message_id, m.sender_id, m.client_id, m.body, m.created_at AS message_created_at, "
            "  mi.file_name AS image_file_name, mi.width AS image_width, mi.height AS image_height "
            "FROM conversations c "
            "JOIN users o ON o.id = IF(c.buyer_id = %s, c.seller_id, c.buyer_id) "
            "LEFT JOIN profiles p ON p.id = o.id "
            "LEFT JOIN listings l ON l.id = c.listing_id "
            "JOIN messages m ON m.id = c.last_message_id "
            "LEFT JOIN message_images mi ON mi.message_id = m.id "
            f"WHERE (c.buyer_id = %s OR c.seller_id = %s) {condition} "
            "ORDER BY c.last_message_id DESC LIMIT %s OFFSET %s",
            (*[user_id] * 11, *params, limit, offset),
        )
        rows = cursor.fetchall()

    result = []
    for row in rows:
        available = bool(row["listing_available"])
        result.append({
            "id": row["id"],
            "created_at": row["created_at"],
            "role": "buyer" if row["is_buyer"] else "seller",
            # Bez osobnego pola „rozmówca mnie zablokował”: aplikacja nie ma tego pokazywać.
            "can_send": bool(row["other_active"]) and not row["blocked_by_me"] and not row["blocked_me"],
            "blocked_by_me": bool(row["blocked_by_me"]),
            "listing": {
                # Niedostępne (usunięte, odrzucone, w weryfikacji): tylko nazwa z początku rozmowy.
                "id": row["listing_id"] if available else None,
                "name": row["current_name"] if available else row["listing_name"],
                "price": row["price"] if available else None,
                "main_image": image_url(row["main_image"]) if available else None,
                "is_available": available,
            },
            "other_user": {
                "id": row["other_id"],
                "username": row["username"],
                "avatar_url": avatar_url(row["avatar_file_name"]),
            },
            "unread_count": row["unread_count"],
            "my_last_read_id": row["my_last_read_id"],
            "other_last_read_id": row["other_last_read_id"],
            "last_message": _message({
                **row, "id": row["message_id"], "conversation_id": row["id"], "created_at": row["message_created_at"],
            }, user_id),
        })
    return result


def list_conversations(user_id: str, query: ConversationQuery):
    condition, params = ("AND c.listing_id = %s", (query.listing_id,)) if query.listing_id is not None else ("", ())
    rows = _conversations(user_id, condition, params, query.limit + 1, query.offset)  # +1: czy jest następna strona
    return {
        "items": rows[:query.limit],
        "next_offset": query.offset + query.limit if len(rows) > query.limit else None,
    }


def get_conversation(user_id: str, conversation_id: str):
    rows = _conversations(user_id, "AND c.id = %s", (conversation_id,), 1)
    if not rows:
        raise _not_found()
    return rows[0]


def unread_count(user_id: str):
    with db.cursor() as cursor:
        cursor.execute(
            "SELECT COUNT(*) FROM conversations c JOIN messages m ON m.conversation_id = c.id "
            "WHERE (c.buyer_id = %s OR c.seller_id = %s) AND m.sender_id <> %s "
            "AND m.id > IF(c.buyer_id = %s, c.buyer_last_read_id, c.seller_last_read_id)",
            (user_id,) * 4,
        )
        return {"unread_count": cursor.fetchone()[0]}


def list_messages(user_id: str, conversation_id: str, query: MessageQuery):
    """Zawsze od najstarszej do najnowszej; bez parametrów ostatnia strona."""
    forward = query.after is not None
    condition, params = "", []
    if forward:
        condition, params = "AND m.id > %s", [query.after]
    elif query.before is not None:
        condition, params = "AND m.id < %s", [query.before]
    with db.cursor(dictionary=True) as cursor:
        cursor.execute(
            "SELECT 1 FROM conversations WHERE id = %s AND (buyer_id = %s OR seller_id = %s)",
            (conversation_id, user_id, user_id),
        )
        if cursor.fetchone() is None:
            raise _not_found()
        cursor.execute(
            f"{_MESSAGES} WHERE m.conversation_id = %s {condition} "
            f"ORDER BY m.id {'ASC' if forward else 'DESC'} LIMIT %s",
            (conversation_id, *params, query.limit + 1),
        )
        rows = cursor.fetchall()
    page = rows[:query.limit]
    if not forward:
        page.reverse()
    return {"items": [_message(row, user_id) for row in page], "has_more": len(rows) > query.limit}


def send_message(
    user_id: str, conversation_id: str, data: NewMessage | ImageMessage, upload: UploadFile | None = None
):
    _check_limit(_message_limiter, user_id)
    if upload is None:
        return _save_message(user_id, conversation_id, data, None)[0]
    _check_limit(_image_limiter, user_id)
    image = store_image(upload)
    created = False
    try:
        message, created = _save_message(user_id, conversation_id, data, image)
    finally:
        # Błąd albo ponowienie zapisanej już wiadomości: ten plik do niczego nie należy.
        if not created:
            discard_image(image)
    return message


def _save_message(
    user_id: str, conversation_id: str, data: NewMessage | ImageMessage, image: dict | None
) -> tuple[dict, bool]:
    """Zwraca (wiadomość, czy powstała teraz)."""
    client_id = str(data.client_id) if data.client_id else None
    with db.cursor(transaction=True, dictionary=True) as cursor:
        # Blokada sprawia też, że id w rozmowie są zatwierdzane po kolei, więc `after` nic nie pominie.
        conversation = _lock(cursor, conversation_id, user_id)
        other_id = conversation[f"{conversation['other']}_id"]

        created = False
        row = None
        if client_id is not None:
            cursor.execute(
                f"{_MESSAGES} WHERE m.conversation_id = %s AND m.sender_id = %s AND m.client_id = %s",
                (conversation_id, user_id, client_id),
            )
            row = cursor.fetchone()
        if row is None:
            cursor.execute(
                "SELECT blocker_id FROM user_blocks WHERE (blocker_id = %s AND blocked_id = %s) "
                "OR (blocker_id = %s AND blocked_id = %s)",
                (user_id, other_id, other_id, user_id),
            )
            blockers = {block["blocker_id"] for block in cursor.fetchall()}
            if user_id in blockers:
                raise _error(
                    status.HTTP_409_CONFLICT, "USER_BLOCKED", "Zablokowano tę osobę. Odblokuj ją, aby napisać."
                )
            cursor.execute("SELECT 1 FROM users WHERE id = %s AND is_active = 1 AND is_banned = 0", (other_id,))
            # Zablokowany dostaje ten sam błąd co przy banie, żeby nie dowiedział się o blokadzie wprost.
            if cursor.fetchone() is None or other_id in blockers:
                raise _error(
                    status.HTTP_409_CONFLICT, "RECIPIENT_UNAVAILABLE", "Ten użytkownik nie może już odbierać wiadomości."
                )
            cursor.execute(
                "INSERT INTO messages (conversation_id, sender_id, client_id, body, created_at) "
                "VALUES (%s, %s, %s, %s, UTC_TIMESTAMP(3))",
                (conversation_id, user_id, client_id, data.body),
            )
            message_id = cursor.lastrowid
            if image is not None:
                cursor.execute(
                    "INSERT INTO message_images (message_id, file_name, width, height) VALUES (%s, %s, %s, %s)",
                    (message_id, image["file_name"], image["width"], image["height"]),
                )
            cursor.execute(
                "UPDATE conversations SET last_message_id = %s WHERE id = %s", (message_id, conversation_id)
            )
            cursor.execute(f"{_MESSAGES} WHERE m.id = %s", (message_id,))
            row = cursor.fetchone()
            created = True

    # Dopiero po zatwierdzeniu: odbiorca może od razu pobrać wiadomość przez REST.
    if created:
        publish({uid: {"type": "message", "message": _message(row, uid)} for uid in (user_id, other_id)})
        notify_message(other_id, row)
    return _message(row, user_id), created


def start_conversation(
    user_id: str, data: StartConversation | StartImageConversation, upload: UploadFile | None = None
):
    """Wiadomość do autora ogłoszenia; druga w tej samej sprawie trafia do istniejącej rozmowy."""
    with db.cursor(dictionary=True) as cursor:
        cursor.execute(
            "SELECT l.user_id, l.name FROM listings l JOIN users u ON u.id = l.user_id "
            "WHERE l.id = %s AND (l.user_id = %s OR (l.verification_status = 'accepted' AND u.is_banned = 0))",
            (data.listing_id, user_id),
        )
        listing = cursor.fetchone()
    if listing is None:
        raise _listing_not_found()
    if listing["user_id"] == user_id:
        raise _error(status.HTTP_409_CONFLICT, "OWN_LISTING", "Nie możesz napisać do siebie.")

    conversation_id = _find(user_id, data.listing_id)
    if conversation_id is None:
        _check_limit(_conversation_limiter, user_id)
        conversation_id = str(uuid.uuid4())
        try:
            with db.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO conversations (id, listing_id, listing_name, buyer_id, seller_id, created_at) "
                    "VALUES (%s, %s, %s, %s, %s, UTC_TIMESTAMP(3))",
                    (conversation_id, data.listing_id, listing["name"], user_id, listing["user_id"]),
                )
        except IntegrityError:
            # Równoległe pierwsze wysłanie (istnieje już) albo ogłoszenie właśnie usunięto.
            conversation_id = _find(user_id, data.listing_id)
            if conversation_id is None:
                raise _listing_not_found()
    return send_message(user_id, conversation_id, data, upload)


def _find(buyer_id: str, listing_id: str) -> str | None:
    with db.cursor() as cursor:
        cursor.execute(
            "SELECT id FROM conversations WHERE listing_id = %s AND buyer_id = %s", (listing_id, buyer_id)
        )
        row = cursor.fetchone()
    return row[0] if row else None


def mark_read(user_id: str, conversation_id: str, message_id: int):
    with db.cursor(transaction=True, dictionary=True) as cursor:
        conversation = _lock(cursor, conversation_id, user_id)
        column = f"{conversation['me']}_last_read_id"
        # Nie dalej niż ostatnia wiadomość, inaczej przyszłe byłyby od razu przeczytane.
        last_read_id = min(message_id, conversation["last_message_id"] or 0)
        changed = last_read_id > conversation[column]
        if changed:
            cursor.execute(f"UPDATE conversations SET {column} = %s WHERE id = %s", (last_read_id, conversation_id))
    if changed:
        other_id = conversation[f"{conversation['other']}_id"]
        publish({
            uid: {"type": "read", "conversation_id": conversation_id, "by_me": uid == user_id,
                  "last_read_id": last_read_id}
            for uid in (user_id, other_id)
        })
