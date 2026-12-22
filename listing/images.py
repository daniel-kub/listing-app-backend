"""Zdjęcia ogłoszeń: walidacja, kompresja do WebP i zapis na dysku.

Pliki trafiają do `UPLOAD_DIR/listings/<uuid>.webp`; w bazie (`listing_images.file_name`)
jest tylko sama nazwa pliku.
"""
import io
import uuid
from pathlib import Path

from fastapi import HTTPException, UploadFile, status  # type: ignore
from PIL import Image, ImageOps, UnidentifiedImageError  # type: ignore

import config

MAX_IMAGES = 10
MAX_FILE_BYTES = 10 * 1024 * 1024        # 10 MB na plik przed kompresją
MAX_PIXELS = 50_000_000                  # ochrona przed "decompression bomb"
MAX_DIMENSION = 1920                     # dłuższy bok po zmniejszeniu
WEBP_QUALITY = 80
ALLOWED_FORMATS = ("JPEG", "PNG", "WEBP")

LISTING_IMAGES_DIR = Path(config.UPLOAD_DIR) / "listings"
# Pod tym adresem main.py serwuje pliki z LISTING_IMAGES_DIR (nazwy to losowe UUID).
LISTING_IMAGES_URL = "/media/listings"


def image_url(file_name: str | None) -> str | None:
    return f"{LISTING_IMAGES_URL}/{file_name}" if file_name else None


def _image_error(code: str, message: str, index: int, http_status=status.HTTP_422_UNPROCESSABLE_CONTENT):
    return HTTPException(status_code=http_status, detail={"code": code, "message": message, "index": index})


def to_webp(upload: UploadFile, index: int, max_dimension: int = MAX_DIMENSION) -> bytes:
    """Zwraca zdjęcie jako WebP: obrócone wg EXIF, zmniejszone, bez metadanych (np. GPS)."""
    data = upload.file.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise _image_error(
            "IMAGE_TOO_LARGE",
            f"Zdjęcie jest za duże (maks. {MAX_FILE_BYTES // (1024 * 1024)} MB).",
            index,
            status.HTTP_413_CONTENT_TOO_LARGE,
        )

    try:
        with Image.open(io.BytesIO(data), formats=ALLOWED_FORMATS) as source:
            # open() czyta tylko nagłówek, więc rozmiar sprawdzamy przed dekodowaniem.
            if source.width * source.height > MAX_PIXELS:
                raise _image_error("IMAGE_TOO_LARGE", "Zdjęcie ma za dużą rozdzielczość.", index)
            image = ImageOps.exif_transpose(source)
            image.thumbnail((max_dimension, max_dimension), Image.Resampling.LANCZOS)
            has_alpha = image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info)
            image = image.convert("RGBA" if has_alpha else "RGB")
            icc_profile = image.info.get("icc_profile")
            image.info = {}  # bez EXIF/XMP — zostaje tylko profil kolorów
            out = io.BytesIO()
            image.save(out, "WEBP", quality=WEBP_QUALITY, method=4, icc_profile=icc_profile)
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError, ValueError):
        raise _image_error(
            "INVALID_IMAGE", "Nieprawidłowy plik zdjęcia (dozwolone: JPEG, PNG, WebP).", index
        )
    return out.getvalue()


def save_images(images: list[bytes], directory: Path = LISTING_IMAGES_DIR) -> list[str]:
    """Zapisuje pliki i zwraca ich nazwy; przy błędzie usuwa to, co zdążyło się zapisać."""
    directory.mkdir(parents=True, exist_ok=True)
    names: list[str] = []
    try:
        for data in images:
            name = f"{uuid.uuid4().hex}.webp"
            with open(directory / name, "xb") as file:
                names.append(name)
                file.write(data)
    except BaseException:
        delete_images(names, directory)
        raise
    return names


def delete_images(names: list[str], directory: Path = LISTING_IMAGES_DIR):
    for name in names:
        (directory / name).unlink(missing_ok=True)
