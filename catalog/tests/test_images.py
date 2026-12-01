import io
import re

import pytest
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image

from accounts.tests.factories import SuperuserFactory
from catalog.images import (
    MAX_IMAGE_BYTES,
    MAX_IMAGE_PIXELS,
    detect_image_format,
    prepare_product_image,
    validate_product_image,
)
from catalog.models import Category, Product


def make_image(image_format: str, name: str, size=(40, 30)) -> SimpleUploadedFile:
    buffer = io.BytesIO()
    Image.new("RGB", size, (69, 0, 18)).save(buffer, format=image_format)
    return SimpleUploadedFile(name, buffer.getvalue())


@pytest.mark.parametrize(
    ("image_format", "name"), [("PNG", "a.png"), ("JPEG", "a.jpg"), ("WEBP", "a.webp")]
)
def test_jpeg_png_and_webp_are_accepted(image_format, name):
    validate_product_image(make_image(image_format, name))  # no error


@pytest.mark.parametrize(
    ("upload", "message"),
    [
        (SimpleUploadedFile("notes.jpg", b"just some text, not a picture"), "JPEG, PNG or WebP"),
        (make_image("GIF", "anim.gif"), "JPEG, PNG or WebP"),
        (make_image("BMP", "bitmap.png"), "JPEG, PNG or WebP"),
        (SimpleUploadedFile("huge.png", b"\0" * (MAX_IMAGE_BYTES + 1)), "larger than 5 MB"),
    ],
    ids=["text-renamed-jpg", "gif", "bmp-renamed-png", "over-5mb"],
)
def test_bad_uploads_are_rejected_with_clear_message(upload, message):
    with pytest.raises(ValidationError, match=message):
        validate_product_image(upload)


def test_validation_leaves_file_readable_from_the_start():
    upload = make_image("PNG", "a.png")
    validate_product_image(upload)
    assert upload.read(8) == b"\x89PNG\r\n\x1a\n"


@pytest.mark.django_db
def test_admin_upload_is_stored_under_random_name_in_media(client, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path / "media"
    client.force_login(SuperuserFactory())
    # A JPEG with an unsafe, misleading name: the stored name must ignore it.
    upload = make_image("JPEG", "../../static/evil name.png")
    response = client.post(
        reverse("admin:catalog_product_add"),
        {
            "title": "Buff Cap",
            "category": Category.objects.get(name="Merchandise").pk,
            "description": "",
            "price": "15.00",
            "image": upload,
            "alt_text": "",
            "low_stock_threshold": "5",
            "is_active": "on",
        },
    )
    assert response.status_code == 302
    product = Product.objects.get(title="Buff Cap")
    assert re.fullmatch(r"products/[0-9a-f]{32}\.jpg", product.image.name)
    stored = settings.MEDIA_ROOT / product.image.name
    assert stored.is_file()
    assert settings.STATICFILES_DIRS[0] not in stored.parents


@pytest.mark.django_db
def test_admin_rejects_renamed_text_file(client, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path / "media"
    client.force_login(SuperuserFactory())
    response = client.post(
        reverse("admin:catalog_product_add"),
        {
            "title": "Buff Cap",
            "category": Category.objects.get(name="Merchandise").pk,
            "price": "15.00",
            "image": SimpleUploadedFile("cap.jpg", b"not an image"),
            "low_stock_threshold": "5",
        },
    )
    assert response.status_code == 200
    assert not Product.objects.filter(title="Buff Cap").exists()


# --- Phase 13: stronger checks ------------------------------------------------------


def image_bytes(image_format="PNG", size=(40, 30), mode="RGB", **save) -> bytes:
    buffer = io.BytesIO()
    Image.new(mode, size, 0).save(buffer, format=image_format, **save)
    return buffer.getvalue()


def upload(data: bytes, name="photo.png") -> SimpleUploadedFile:
    return SimpleUploadedFile(name, data)


def test_40_megapixels_is_accepted_one_more_pixel_is_not():
    # 1-bit PNGs: tiny files, but the header says how many pixels they unpack to.
    at_limit = upload(image_bytes(size=(8000, 5000), mode="1"))
    over_limit = upload(image_bytes(size=(MAX_IMAGE_PIXELS + 1, 1), mode="1"))
    assert MAX_IMAGE_PIXELS == 8000 * 5000

    validate_product_image(at_limit)  # no error
    with pytest.raises(ValidationError, match="too many pixels") as refused:
        validate_product_image(over_limit)
    assert refused.value.code == "image_too_many_pixels"


def test_pixel_limit_is_also_checked_before_decoding(monkeypatch):
    monkeypatch.setattr("catalog.images.MAX_IMAGE_PIXELS", 1199)
    with pytest.raises(ValidationError, match="too many pixels"):
        prepare_product_image(upload(image_bytes(size=(40, 30))))


@pytest.mark.parametrize(
    "size",
    [(40, 30), (50, 50)],
    ids=["pillow-warning", "pillow-error"],
)
def test_decompression_bombs_are_refused_not_crashed_on(monkeypatch, size):
    # Pillow warns above MAX_IMAGE_PIXELS and refuses above twice that.
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1000)
    bomb = upload(image_bytes(size=size))

    with pytest.raises(ValidationError, match="too many pixels"):
        validate_product_image(bomb)
    with pytest.raises(ValidationError, match="too many pixels"):
        prepare_product_image(bomb)
    assert detect_image_format(bomb) is None


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (image_bytes("PNG")[:60], "damaged or incomplete"),
        (b"\x89PNG\r\n\x1a\n" + b"rubbish" * 20, "JPEG, PNG or WebP"),
        (b"\xff\xd8\xff" + b"\0" * 50, "JPEG, PNG or WebP"),
        (b"", "JPEG, PNG or WebP"),
    ],
    ids=["truncated-png", "png-signature-then-rubbish", "jpeg-signature-only", "empty"],
)
def test_malformed_files_are_refused(data, message):
    with pytest.raises(ValidationError, match=message):
        validate_product_image(upload(data))


def test_a_jpeg_cut_short_is_refused_when_decoded():
    # A JPEG's header can be fine with the picture data missing: only a full
    # decode notices.
    data = image_bytes("JPEG", size=(400, 300))
    cut = upload(data[: len(data) // 2], "cut.jpg")
    validate_product_image(cut)  # the header is fine
    with pytest.raises(ValidationError, match="damaged or incomplete") as refused:
        prepare_product_image(cut)
    assert refused.value.code == "image_damaged"


@pytest.mark.parametrize("image_format", ["GIF", "BMP", "TIFF", "ICO"])
def test_only_the_jpeg_png_and_webp_readers_are_used(image_format):
    data = image_bytes(image_format, size=(32, 32))
    assert detect_image_format(io.BytesIO(data)) is None
    with pytest.raises(ValidationError, match="JPEG, PNG or WebP"):
        validate_product_image(upload(data, "photo.jpg"))


def test_a_multi_picture_jpeg_counts_as_jpeg():
    buffer = io.BytesIO()
    Image.new("RGB", (40, 30)).save(
        buffer, format="MPO", save_all=True, append_images=[Image.new("RGB", (40, 30))]
    )
    photo = upload(buffer.getvalue(), "camera.jpg")
    validate_product_image(photo)
    stored = prepare_product_image(photo)
    assert stored.name == "photo.jpg"
    assert Image.open(stored).format == "JPEG"


# --- Phase 13: the stored copy ------------------------------------------------------


def opened(content) -> Image.Image:
    content.seek(0)
    return Image.open(content)


@pytest.mark.parametrize(
    ("size", "stored_size"),
    [
        ((1600, 1200), (800, 600)),
        ((801, 400), (800, 400)),
        ((1000, 3000), (800, 2400)),
        ((800, 600), (800, 600)),
        ((400, 300), (400, 300)),
    ],
)
def test_stored_copy_is_at_most_800_wide_keeping_proportions(size, stored_size):
    stored = prepare_product_image(upload(image_bytes("JPEG", size=size), "a.jpg"))
    assert opened(stored).size == stored_size


@pytest.mark.parametrize(
    ("image_format", "extension"), [("JPEG", "jpg"), ("PNG", "png"), ("WEBP", "webp")]
)
def test_stored_copy_keeps_its_format(image_format, extension):
    stored = prepare_product_image(upload(image_bytes(image_format, size=(1200, 900))))
    assert stored.name == f"photo.{extension}"
    assert opened(stored).format == image_format


def test_stored_copy_is_recompressed():
    # A high-quality 1600 px photo: the stored copy is far smaller.
    noise = Image.effect_noise((1600, 1200), 40).convert("RGB")
    buffer = io.BytesIO()
    noise.save(buffer, format="JPEG", quality=100)
    stored = prepare_product_image(upload(buffer.getvalue(), "a.jpg"))
    assert stored.size < buffer.tell() / 4


def test_stored_copy_drops_metadata_such_as_location():
    exif = Image.Exif()
    exif[0x010F] = "PhoneMaker"  # camera make
    exif[0x8825] = {1: "N", 2: (35.0, 11.0, 0.0)}  # GPS info
    data = image_bytes("JPEG", size=(100, 80), exif=exif)
    assert Image.open(io.BytesIO(data)).getexif()

    stored = opened(prepare_product_image(upload(data, "a.jpg")))
    assert not stored.getexif()
    assert "exif" not in stored.info


def test_stored_copy_is_turned_the_right_way_up():
    exif = Image.Exif()
    exif[0x0112] = 6  # Orientation: the camera was turned; show rotated 90°
    data = image_bytes("JPEG", size=(1600, 1200), exif=exif)
    stored = opened(prepare_product_image(upload(data, "a.jpg")))
    # Turned to 1200 × 1600 first, then scaled to 800 wide.
    assert stored.size == (800, 1067)


def test_stored_copy_keeps_the_colour_profile():
    from PIL import ImageCms

    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    data = image_bytes("JPEG", size=(100, 80), icc_profile=profile)
    stored = opened(prepare_product_image(upload(data, "a.jpg")))
    assert stored.info.get("icc_profile") == profile


@pytest.mark.parametrize(
    ("image_format", "mode", "stored_mode"),
    [("JPEG", "CMYK", "RGB"), ("PNG", "RGBA", "RGBA"), ("PNG", "P", "P"), ("WEBP", "RGBA", "RGBA")],
)
def test_stored_copy_uses_a_mode_its_format_can_hold(image_format, mode, stored_mode):
    stored = prepare_product_image(upload(image_bytes(image_format, size=(60, 40), mode=mode)))
    assert opened(stored).mode == stored_mode


def test_validation_and_preparing_leave_the_upload_readable():
    photo = upload(image_bytes("PNG", size=(1200, 900)))
    validate_product_image(photo)
    prepare_product_image(photo)
    assert photo.read(8) == b"\x89PNG\r\n\x1a\n"


@pytest.mark.django_db
def test_admin_upload_is_resized_like_the_dashboard(client, settings):
    client.force_login(SuperuserFactory())
    client.post(
        reverse("admin:catalog_product_add"),
        {
            "title": "Buff Banner",
            "category": Category.objects.get(name="Merchandise").pk,
            "price": "15.00",
            "image": upload(image_bytes("PNG", size=(1600, 400)), "banner.png"),
            "low_stock_threshold": "5",
            "is_active": "on",
        },
    )
    product = Product.objects.get(title="Buff Banner")
    assert product.stock == 0
    assert Image.open(settings.MEDIA_ROOT / product.image.name).size == (800, 200)
