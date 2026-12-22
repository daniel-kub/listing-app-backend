"""Opcjonalne zdjęcie profilowe: plik WebP w `UPLOAD_DIR/avatars`, nazwa w `profiles.avatar_file_name`."""
from pathlib import Path

from fastapi import HTTPException, UploadFile, status  # type: ignore

import config
import db
from listing.images import delete_images, save_images, to_webp

AVATAR_MAX_DIMENSION = 512
AVATARS_DIR = Path(config.UPLOAD_DIR) / "avatars"
# Pod tym adresem main.py serwuje pliki z AVATARS_DIR (nazwy to losowe UUID).
AVATARS_URL = "/media/avatars"


def avatar_url(file_name: str | None) -> str | None:
    return f"{AVATARS_URL}/{file_name}" if file_name else None


def _replace_avatar(user_id: str, file_name: str | None):
    """Podmienia nazwę pliku w bazie i dopiero po commicie usuwa stary plik."""
    with db.cursor(transaction=True) as cursor:
        cursor.execute("SELECT avatar_file_name FROM profiles WHERE id = %s FOR UPDATE", (user_id,))
        row = cursor.fetchone()
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "PROFILE_NOT_FOUND", "message": "Najpierw utwórz profil."},
            )
        cursor.execute("UPDATE profiles SET avatar_file_name = %s WHERE id = %s", (file_name, user_id))
    if row[0]:
        delete_images([row[0]], AVATARS_DIR)


def set_avatar(user_id: str, upload: UploadFile):
    [file_name] = save_images([to_webp(upload, 0, AVATAR_MAX_DIMENSION)], AVATARS_DIR)
    try:
        _replace_avatar(user_id, file_name)
    except BaseException:
        delete_images([file_name], AVATARS_DIR)
        raise
    return {"avatar_url": avatar_url(file_name)}


def remove_avatar(user_id: str):
    _replace_avatar(user_id, None)
