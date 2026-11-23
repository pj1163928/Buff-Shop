"""The Place Order form on the cart page."""

import uuid

from django import forms

OUT_OF_DATE = "This page is out of date. Check your cart, then place your order again."


class CheckoutForm(forms.Form):
    """Carries a one-time token, so submitting the same form twice makes one order."""

    token = forms.UUIDField(widget=forms.HiddenInput)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.is_bound:
            self.initial["token"] = uuid.uuid4()
