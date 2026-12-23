"""Zdjęcia w wiadomościach: `UPLOAD_DIR/chat/<uuid>.webp`, nazwa pliku i wymiary w `message_images`.

Katalog celowo nie jest podpięty pod /media: zdjęcie pobierają tylko uczestnicy rozmowy
(chat/router.py) i admin przy zgłoszeniu (admin/router.py).
"""
import io
from pathlib import Path

from fastapi import HTTPException, UploadFile, status  # type: ignore
from fastapi.responses import FileResponse  # type: ignore
from PIL import Image  # type: ignore

import config
import db
from listing.images import delete_images, save_images, to_webp

CHAT_IMAGES_DIR = Path(config.UPLOAD_DIR) / "chat"


def store_image(upload: UploadFile) -> dict:
    data = to_webp(upload, 0)
    with Image.open(io.BytesIO(data)) as image:
        width, height = image.size
    [file_name] = save_images([data], CHAT_IMAGES_DIR)
    return {"file_name": file_name, "width": width, "height": height}


def discard_image(image: dict):
    delete_images([image["file_name"]], CHAT_IMAGES_DIR)


def _not_found():
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail={"code": "IMAGE_NOT_FOUND", "message": "Nie znaleziono zdjęcia."},
    )


def _file(query: str, params: tuple) -> FileResponse:
    with db.cursor() as cursor:
        cursor.execute(query, params)
        row = cursor.fetchone()
    if row is None or not (CHAT_IMAGES_DIR / row[0]).is_file():
        raise _not_found()
    return FileResponse(
        CHAT_IMAGES_DIR / row[0], media_type="image/webp",
        headers={"Cache-Control": "private, max-age=31536000, immutable"},
    )


def message_image(user_id: str, conversation_id: str, message_id: int) -> FileResponse:
    return _file(
        "SELECT i.file_name FROM message_images i JOIN messages m ON m.id = i.message_id "
        "JOIN conversations c ON c.id = m.conversation_id "
        "WHERE m.id = %s AND c.id = %s AND (c.buyer_id = %s OR c.seller_id = %s)",
        (message_id, conversation_id, user_id, user_id),
    )


def reported_image(report_id: str, message_id: int) -> FileResponse:
    """Dla admina: tylko ze zgłoszonej rozmowy i do ostatniej wiadomości z chwili zgłoszenia."""
    return _file(
        "SELECT i.file_name FROM message_images i JOIN messages m ON m.id = i.message_id "
        "JOIN reports r ON r.conversation_id = m.conversation_id AND m.id <= r.last_message_id "
        "WHERE r.id = %s AND m.id = %s",
        (report_id, message_id),
    )
