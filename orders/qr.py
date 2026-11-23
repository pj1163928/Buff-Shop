"""QR codes for pickup codes, drawn on the server with ``qrcode`` and Pillow."""

import io

import qrcode
from qrcode.constants import ERROR_CORRECT_M


def qr_png(text: str) -> bytes:
    """A PNG QR code for ``text``, with the quiet border scanners need.

    Each module is 10 px, so a 6-character code (QR version 1, 21 modules plus
    a 4-module border) is 290 px square: sharp on a phone screen and easy for
    a laptop webcam to read.
    """
    code = qrcode.QRCode(error_correction=ERROR_CORRECT_M, box_size=10, border=4)
    code.add_data(text)
    code.make(fit=True)
    buffer = io.BytesIO()
    code.make_image().save(buffer)
    return buffer.getvalue()
