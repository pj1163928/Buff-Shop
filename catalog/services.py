"""Adding and editing products: the workflows that span products, stock and files.

* ``create_product()`` saves a new product and records its opening stock
  through the stock helper, together or not at all.
* ``update_product()`` saves staff edits and **never writes stock**.

Both store a newly uploaded photo *before* their transaction (so SQLite's write
lock isn't held while a file is written) and delete it again if the database
work fails. A replaced or removed photo is deleted only after the change is
committed, and a failed delete is logged, never raised: the product is already
saved, and an orphaned file is harmless.
"""

import logging

from django.db import transaction

from stock.models import MovementKind
from stock.services import change_stock

from .models import Product

logger = logging.getLogger(__name__)

OPENING_STOCK_NOTE = "Opening stock"

# Every field staff edit on the product form. Never "stock": it changes only
# through change_stock(), and writing it here would undo any stock change made
# since the product was loaded (a checkout, say).
EDITABLE_FIELDS = (
    "title",
    "category",
    "description",
    "price",
    "image",
    "alt_text",
    "low_stock_threshold",
    "is_active",
)


def create_product(product: Product, *, opening_stock: int, user) -> Product:
    """Save the new, unsaved ``product`` and record its ``opening_stock``.

    Opening stock above 0 is added through ``change_stock()`` as one receive
    movement by ``user``, noted "Opening stock"; 0 records nothing. The product
    and its movement are saved in one transaction: if the movement fails, the
    product isn't created and its stored photo is deleted.

    Raises ``ValueError`` if ``product`` is already saved or its ``stock``
    isn't 0 (stock never starts anywhere but 0), or for an opening stock the
    stock helper refuses.
    """
    if product.pk is not None:
        raise ValueError("create_product() only saves new products.")
    if product.stock != 0:
        raise ValueError("A new product starts at 0 stock; pass opening_stock instead.")

    stored_image = _store_new_image(product)
    try:
        with transaction.atomic():
            product.save()
            if opening_stock:
                change_stock(
                    product,
                    opening_stock,
                    kind=MovementKind.RECEIVE,
                    user=user,
                    reason=OPENING_STOCK_NOTE,
                )
    except BaseException:
        # The row was rolled back: forget its id, and drop the file stored for it.
        product.pk = None
        product._state.adding = True
        _delete_image_file(stored_image)
        raise
    return product


def update_product(product: Product) -> Product:
    """Save staff edits to ``product`` (a saved product): ``EDITABLE_FIELDS`` only.

    Stock is never written, so a stock change made since ``product`` was loaded
    stays. A new photo replaces the old one: the old file is deleted once the
    change is committed. If the save fails, the new file is deleted and the old
    one is kept.
    """
    stored_image = _store_new_image(product)
    try:
        with transaction.atomic():
            # Read under the write lock, so it is the file this save replaces.
            previous_image = (
                Product.objects.filter(pk=product.pk).values_list("image", flat=True).get()
            )
            product.save(update_fields=EDITABLE_FIELDS)
    except BaseException:
        _delete_image_file(stored_image)
        raise

    if previous_image and previous_image != product.image.name:
        transaction.on_commit(lambda: _delete_unused_image(previous_image), robust=True)
    return product


def _store_new_image(product: Product) -> str | None:
    """Write ``product``'s newly uploaded photo to storage; return its stored name.

    Returns None when there is no new photo. Does what ``FileField.pre_save()``
    would do during ``save()``, but before the transaction starts.
    """
    image = product.image
    if image and not image._committed:
        image.save(image.name, image.file, save=False)
        return image.name
    return None


def _delete_unused_image(name: str) -> None:
    """Delete the stored photo ``name`` unless a product still uses it."""
    if not Product.objects.filter(image=name).exists():
        _delete_image_file(name)


def _delete_image_file(name: str | None) -> None:
    """Delete the stored photo ``name``. A failure is logged, never raised."""
    if not name:
        return
    storage = Product._meta.get_field("image").storage
    try:
        storage.delete(name)
    except Exception:
        logger.warning("Couldn't delete the product image file %s", name, exc_info=True)
