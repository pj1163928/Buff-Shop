"""Product image checks, processing and storage names.

Uploads are checked by Pillow from their contents, never from their file name
or the browser-supplied type, and only Pillow's JPEG, PNG and WebP readers are
allowed to open them. ``prepare_product_image()`` then decodes the whole image
and stores one copy: at most ``MAX_IMAGE_WIDTH`` wide, re-compressed, the right
way up, with its metadata (camera details, GPS location) removed. The original
is never stored. Stored files get a random name.
"""

import io
import struct
import uuid
import warnings
from dataclasses import dataclass
from typing import IO

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MB
# Pixels, not bytes: a small file can unpack into a huge image (a
# "decompression bomb"). 40 megapixels is e.g. 8000 × 5000, beyond any phone.
MAX_IMAGE_PIXELS = 40_000_000
MAX_IMAGE_WIDTH = 800

# Pillow format name -> the extension used for the stored file.
ALLOWED_IMAGE_FORMATS = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}
# The only readers Pillow may use to open an upload.
_PILLOW_READERS = tuple(ALLOWED_IMAGE_FORMATS)
# Pillow reports a JPEG with extra pictures (MPO, common from phone cameras) as
# "MPO". It is a JPEG file, and it is stored as a plain JPEG.
_FORMAT_ALIASES = {"MPO": "JPEG"}

# How each format is re-compressed.
_SAVE_OPTIONS = {
    "JPEG": {"quality": 82, "optimize": True, "progressive": True},
    "PNG": {"optimize": True},
    "WEBP": {"quality": 80, "method": 4},
}

TOO_LARGE_MESSAGE = "This image is larger than 5 MB. Please upload a smaller file."
WRONG_FORMAT_MESSAGE = "Upload a JPEG, PNG or WebP image. This file isn't one of those."
TOO_MANY_PIXELS_MESSAGE = (
    "This image has too many pixels: the limit is 40 megapixels, such as "
    "8000 × 5000. Please upload a smaller image."
)
DAMAGED_MESSAGE = (
    "This image file is damaged or incomplete, so it can't be used. "
    "Please upload it again or choose another."
)


class TooManyPixels(Exception):
    """Pillow refused to open an image as a possible decompression bomb."""


class DamagedImage(Exception):
    """A JPEG, PNG or WebP header was found, but the file is broken or cut short."""


@dataclass(frozen=True)
class ImageInfo:
    """What an image file's header says: its format and size in pixels."""

    format: str
    width: int
    height: int


def _open(file: IO[bytes]) -> Image.Image:
    """Open ``file`` with only the allowed readers, treating Pillow's
    decompression-bomb warning as an error. Raises ``TooManyPixels`` for one.
    """
    file.seek(0)
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        try:
            return Image.open(file, formats=_PILLOW_READERS)
        except (Image.DecompressionBombError, Image.DecompressionBombWarning) as bomb:
            raise TooManyPixels from bomb


def inspect_image(file: IO[bytes]) -> ImageInfo | None:
    """Return the format and size of ``file`` if it is a JPEG, PNG or WebP, else None.

    Reads only the header (and, for PNG, checks its chunk checksums), so it is
    quick even for a huge image. Raises ``TooManyPixels`` if Pillow sees a
    possible decompression bomb, and ``DamagedImage`` if the format is
    recognised but the file is broken. The file position is restored afterwards.
    """
    start = file.tell() if hasattr(file, "tell") else 0
    try:
        try:
            image = _open(file)
        except (UnidentifiedImageError, OSError, SyntaxError, ValueError, EOFError):
            return None
        with image:
            info = ImageInfo(
                _FORMAT_ALIASES.get(image.format, image.format), image.width, image.height
            )
            if info.format not in ALLOWED_IMAGE_FORMATS:
                return None
            try:
                image.verify()
            except (OSError, SyntaxError, ValueError, EOFError, struct.error) as broken:
                raise DamagedImage from broken
        return info
    finally:
        file.seek(start)


def detect_image_format(file: IO[bytes]) -> str | None:
    """Return ``"JPEG"``, ``"PNG"`` or ``"WEBP"`` for ``file``, or None for anything else.

    Reads the file's contents, so a text file renamed to ``.jpg`` gives None.
    The file position is restored afterwards.
    """
    try:
        info = inspect_image(file)
    except (TooManyPixels, DamagedImage):
        return None
    return info.format if info else None


def validate_product_image(file) -> None:
    """Refuse anything over 5 MB or 40 megapixels, damaged, or not really a JPEG, PNG or WebP.

    Raises ``ValidationError`` with a message the person uploading can act on.
    Checks the header only: ``prepare_product_image()`` decodes the whole image.
    """
    if file.size > MAX_IMAGE_BYTES:
        raise ValidationError(TOO_LARGE_MESSAGE, code="image_too_large")
    try:
        info = inspect_image(file)
    except TooManyPixels:
        raise ValidationError(TOO_MANY_PIXELS_MESSAGE, code="image_too_many_pixels") from None
    except DamagedImage:
        raise ValidationError(DAMAGED_MESSAGE, code="image_damaged") from None
    if info is None:
        raise ValidationError(WRONG_FORMAT_MESSAGE, code="image_wrong_format")
    if info.width * info.height > MAX_IMAGE_PIXELS:
        raise ValidationError(TOO_MANY_PIXELS_MESSAGE, code="image_too_many_pixels")


def prepare_product_image(file: IO[bytes]) -> ContentFile:
    """Return the copy of an uploaded product photo that gets stored.

    Call it after ``validate_product_image()``. It decodes the whole image,
    turns it the right way up (phone photos record their rotation separately),
    scales it down to at most ``MAX_IMAGE_WIDTH`` wide, keeping its proportions,
    and re-compresses it in the same format. Metadata such as camera details
    and GPS location is dropped; the colour profile is kept.

    Raises ``ValidationError`` if the image can't be fully decoded (damaged or
    cut short), or has too many pixels.
    """
    try:
        with _open(file) as original:
            image_format = _FORMAT_ALIASES.get(original.format, original.format)
            if image_format not in ALLOWED_IMAGE_FORMATS:
                raise ValidationError(WRONG_FORMAT_MESSAGE, code="image_wrong_format")
            if original.width * original.height > MAX_IMAGE_PIXELS:
                raise ValidationError(TOO_MANY_PIXELS_MESSAGE, code="image_too_many_pixels")
            original.load()
            icc_profile = original.info.get("icc_profile")
            image = ImageOps.exif_transpose(original)
    except TooManyPixels:
        raise ValidationError(TOO_MANY_PIXELS_MESSAGE, code="image_too_many_pixels") from None
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, EOFError, struct.error):
        raise ValidationError(DAMAGED_MESSAGE, code="image_damaged") from None
    finally:
        file.seek(0)

    if image.width > MAX_IMAGE_WIDTH:
        height = max(1, round(image.height * MAX_IMAGE_WIDTH / image.width))
        image = image.resize((MAX_IMAGE_WIDTH, height), Image.Resampling.LANCZOS)
    image = _convertible_for(image, image_format)

    options = dict(_SAVE_OPTIONS[image_format])
    if icc_profile:
        options["icc_profile"] = icc_profile
    buffer = io.BytesIO()
    image.save(buffer, format=image_format, **options)
    return ContentFile(buffer.getvalue(), name=f"photo.{ALLOWED_IMAGE_FORMATS[image_format]}")


def _convertible_for(image: Image.Image, image_format: str) -> Image.Image:
    """``image`` in a colour mode its format can save (e.g. a CMYK JPEG becomes RGB)."""
    has_alpha = image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info
    if image_format == "JPEG" and image.mode not in ("RGB", "L"):
        return image.convert("RGB")
    if image_format == "WEBP" and image.mode not in ("RGB", "RGBA"):
        return image.convert("RGBA" if has_alpha else "RGB")
    return image


def product_image_path(instance, filename: str) -> str:
    """Storage path for a product image: a random name, never the uploaded one.

    The extension comes from the detected format, not from ``filename``.
    """
    extension = ALLOWED_IMAGE_FORMATS.get(detect_image_format(instance.image.file) or "", "img")
    return f"products/{uuid.uuid4().hex}.{extension}"
