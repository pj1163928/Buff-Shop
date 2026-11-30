"""The ``<order_number:…>`` URL converter, shared by the customer and staff order URLs.

It is registered once, when this module is first imported: Django refuses to
register the same converter name twice, so every URL module imports it from here.
"""

from django.urls import register_converter


class OrderNumberConverter:
    """Matches an order number such as ``BUF-2026-01042`` in a URL."""

    regex = r"BUF-[0-9]{4}-[0-9]{5,}"

    def to_python(self, value: str) -> str:
        return value

    def to_url(self, value: str) -> str:
        return value


register_converter(OrderNumberConverter, "order_number")
