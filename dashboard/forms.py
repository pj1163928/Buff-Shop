"""Forms for the staff dashboard."""

import uuid

from django import forms

from accounts.forms import SignUpForm
from accounts.models import MAX_ACCOUNT_REASON_LENGTH, User, normalize_email
from catalog.forms import ProductImageField
from catalog.models import Product
from orders.models import OrderStatus
from orders.services import MAX_STATUS_REASON_LENGTH
from stock.models import MovementKind
from stock.services import MAX_REASON_LENGTH, MAX_STOCK_CHANGE


class StockChangeForm(forms.Form):
    """Shared by Receive Stock and Stock Adjustment.

    Every form carries a one-time submission token, so posting it twice (a
    double click, or the browser resending it) applies the change only once.
    The page holds both forms, so each has its own prefix and ``action``.
    """

    action: str
    kind: MovementKind

    token = forms.UUIDField(widget=forms.HiddenInput, required=False)

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("prefix", self.action)
        super().__init__(*args, **kwargs)
        if not self.is_bound:
            self.initial["token"] = uuid.uuid4()

    def clean(self):
        cleaned = super().clean()
        # The token is hidden, so a problem with it is reported for the whole form.
        if not cleaned.get("token"):
            self.add_error(None, "This form is out of date. Reload the page and try again.")
        return cleaned


class ReceiveStockForm(StockChangeForm):
    """Receive Stock: a positive amount, with an optional note."""

    action = "receive"
    kind = MovementKind.RECEIVE

    amount = forms.IntegerField(
        label="Amount received",
        min_value=1,
        max_value=MAX_STOCK_CHANGE,
        help_text=f"Units delivered: a whole number from 1 to {MAX_STOCK_CHANGE:,}.",
        error_messages={
            "min_value": "Enter an amount of at least 1.",
            "max_value": f"Enter an amount of at most {MAX_STOCK_CHANGE:,}.",
        },
    )
    reason = forms.CharField(
        label="Note",
        required=False,
        max_length=MAX_REASON_LENGTH,
        help_text="Optional, such as a delivery or invoice reference.",
    )


class StockAdjustmentForm(StockChangeForm):
    """Stock Adjustment: a positive or negative amount, with a required reason."""

    action = "adjust"
    kind = MovementKind.ADJUST

    amount = forms.IntegerField(
        label="Change in stock",
        min_value=-MAX_STOCK_CHANGE,
        max_value=MAX_STOCK_CHANGE,
        help_text="Add units with a positive number. Remove units with a minus sign, e.g. -2.",
        error_messages={
            "min_value": f"Remove at most {MAX_STOCK_CHANGE:,} units at a time.",
            "max_value": f"Add at most {MAX_STOCK_CHANGE:,} units at a time.",
        },
    )
    reason = forms.CharField(
        label="Reason",
        max_length=MAX_REASON_LENGTH,
        help_text="Why the count changed, e.g. “2 damaged in storage” or “Recount”.",
        error_messages={"required": "Enter a reason for the adjustment."},
    )

    def clean_amount(self) -> int:
        amount = self.cleaned_data["amount"]
        if amount == 0:
            raise forms.ValidationError("Enter a change other than 0.")
        return amount


STOCK_FORMS: dict[str, type[StockChangeForm]] = {
    form.action: form for form in (ReceiveStockForm, StockAdjustmentForm)
}


# --- Order actions -------------------------------------------------------------------


class OrderActionForm(forms.Form):
    """Advance or undo: carries the status the staff member saw on the page.

    The move is made from that status only, so a double click, or two staff
    acting at once, can't skip a status (``change_status()`` refuses a stale one).
    """

    status = forms.ChoiceField(choices=OrderStatus.choices, widget=forms.HiddenInput)


class StaffCancelForm(OrderActionForm):
    """Cancel by staff: the status seen, plus the reason the customer will read."""

    reason = forms.CharField(
        label="Reason for cancelling",
        max_length=MAX_STATUS_REASON_LENGTH,
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text=(
            "The customer sees this on their order as “Cancelled by store: …”. "
            f"At most {MAX_STATUS_REASON_LENGTH} characters."
        ),
        # CharField strips spaces first, so a blank reason counts as missing.
        error_messages={"required": "Enter a reason for cancelling. The customer will see it."},
    )


class OverrideForm(OrderActionForm):
    """Superuser override: the status seen, the target, a staff-only reason and,
    for a cancel, an optional message the customer sees.
    """

    new_status = forms.ChoiceField(
        label="Move this order to",
        choices=[("", "Choose a status")] + OrderStatus.choices,
        error_messages={"required": "Choose the status to move this order to."},
    )
    reason = forms.CharField(
        label="Reason for the override (staff only)",
        max_length=MAX_STATUS_REASON_LENGTH,
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text=(
            "Recorded in the order's history as an override, with your name. Staff "
            f"see it; the customer never does. At most {MAX_STATUS_REASON_LENGTH} characters."
        ),
        # CharField strips spaces first, so a blank reason counts as missing.
        error_messages={"required": "Enter a reason for the override. It is kept in the history."},
    )
    customer_message = forms.CharField(
        label="Message to the customer (only when cancelling)",
        max_length=MAX_STATUS_REASON_LENGTH,
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
        help_text=(
            "Optional. Shown to the customer as “Cancelled by store: …”. Left blank, "
            f"they see “Cancelled by store”. At most {MAX_STATUS_REASON_LENGTH} characters."
        ),
    )

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("customer_message") and cleaned.get("new_status") != OrderStatus.CANCELLED:
            self.add_error(
                "customer_message",
                "A message to the customer is only sent when cancelling. Leave it blank.",
            )
        return cleaned

    def __init__(self, *args, **kwargs):
        # The order page also holds the staff cancel form, which has a ``reason``
        # field too. Its own ids keep each label, help text and error tied to its
        # own box. Only the ids change; the posted field names stay the same.
        kwargs.setdefault("auto_id", "id_override_%s")
        super().__init__(*args, **kwargs)


# --- Pickup verification ------------------------------------------------------------


class PickupCodeForm(forms.Form):
    """The code the customer shows at the counter, typed by staff.

    Case, spaces and the hyphen don't matter: the code is normalised and
    checked by ``orders.services`` before any order is looked up.
    """

    code = forms.CharField(
        label="Pickup code",
        # Generous, so a pasted code with spaces still fits; anything longer
        # can't be a pickup code.
        max_length=20,
        help_text="6 characters, e.g. K7F-29Q. Case and the hyphen don't matter.",
        error_messages={
            "required": "Enter the pickup code.",
            "max_length": "That is too long for a pickup code. Codes look like K7F-29Q.",
        },
        widget=forms.TextInput(
            attrs={
                "autocomplete": "off",
                "autocapitalize": "characters",
                "spellcheck": "false",
                "class": "font-mono uppercase tracking-widest",
            }
        ),
    )


# --- Products ------------------------------------------------------------------------

MAX_LOW_STOCK_THRESHOLD = 10_000


class ProductForm(forms.ModelForm):
    """Edit a product. Stock is not a field: it changes only through recorded actions.

    The photo is optional. A new upload is checked and resized while the form
    is validated (``ProductImageField``); ``remove_image`` removes the current
    photo. An invalid upload leaves the saved photo as it was.

    Blank alt text becomes the title (``Product.save()``). On an edit, alt text
    still equal to the old title follows a new title, so it never describes the
    photo with a stale name.
    """

    remove_image = forms.BooleanField(
        label="Remove the current photo",
        required=False,
        help_text="Customers will see the placeholder picture instead.",
    )
    low_stock_threshold = forms.IntegerField(
        label="Low-stock threshold",
        min_value=0,
        max_value=MAX_LOW_STOCK_THRESHOLD,
        help_text="Show “Low Stock” at or below this many units, e.g. 5.",
        error_messages={
            "required": "Enter a low-stock threshold (0 or more).",
            "min_value": "Enter a threshold of 0 or more.",
            "max_value": f"Enter a threshold of at most {MAX_LOW_STOCK_THRESHOLD:,}.",
        },
    )

    class Meta:
        model = Product
        fields = [
            "title",
            "category",
            "description",
            "price",
            "image",
            "alt_text",
            "low_stock_threshold",
            "is_active",
        ]
        field_classes = {"image": ProductImageField}
        labels = {
            "price": "Price ($)",
            "image": "Photo",
            "alt_text": "Photo description (alt text)",
            "is_active": "Active: customers can see and order it",
        }
        help_texts = {
            "title": "Put sizes in the name, e.g. “Buff Hoodie – Medium”.",
            "price": "In dollars, e.g. 24.99.",
            "image": (
                "Optional. A JPEG, PNG or WebP photo up to 5 MB. It is resized to 800 pixels wide."
            ),
            "alt_text": (
                "Describes the photo for people who can't see it. Leave blank to use the title."
            ),
            "is_active": (
                "Untick to stop selling it: it leaves the catalog, search and "
                "carts. Past orders are unchanged. Products are never deleted."
            ),
        }
        error_messages = {
            "title": {"required": "Enter a title."},
            "category": {"required": "Choose a category."},
            "price": {
                "required": "Enter a price.",
                "invalid": "Enter a price in dollars, e.g. 24.99.",
                "min_value": "Enter a price of 0.00 or more.",
                "max_digits": "Enter a price below $1,000,000.",
                "max_whole_digits": "Enter a price below $1,000,000.",
                "max_decimal_places": "Enter a price with at most 2 decimal places (cents).",
            },
        }
        widgets = {
            "description": forms.Textarea(attrs={"rows": 4}),
            "price": forms.NumberInput(attrs={"step": "0.01", "min": "0", "inputmode": "decimal"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].empty_label = "Choose a category"
        # What is saved now, before this form changes the instance: the page
        # shows the saved photo even when the form comes back with errors.
        self.saved_title = self.instance.title
        self.saved_alt_text = self.instance.alt_text
        self.saved_image = self.instance.image.name or ""
        if not self.saved_image:
            del self.fields["remove_image"]

    @property
    def saved_image_url(self) -> str:
        """The URL of the photo saved now, or "" if there is none."""
        if not self.saved_image:
            return ""
        return Product._meta.get_field("image").storage.url(self.saved_image)

    @property
    def photo_needs_choosing_again(self) -> bool:
        """A valid photo was chosen, but other errors mean it wasn't saved.

        Browsers don't keep a chosen file when a page comes back, so the page
        asks for it again.
        """
        return (
            self.is_bound
            and bool(self.errors)
            and bool(self.files.get(self.add_prefix("image")))
            and "image" not in self.errors
        )

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("remove_image"):
            if self.files.get(self.add_prefix("image")):
                self.add_error(
                    "remove_image",
                    "Choose a new photo or remove the current one, not both.",
                )
            else:
                cleaned["image"] = ""

        title = cleaned.get("title")
        alt_text = (cleaned.get("alt_text") or "").strip()
        if (
            self.instance.pk
            and title
            and title != self.saved_title
            and alt_text == self.saved_title
        ):
            cleaned["alt_text"] = ""  # becomes the new title on save
        return cleaned


class ProductCreateForm(ProductForm):
    """Add a product: the edit fields, plus the stock on hand to start with."""

    opening_stock = forms.IntegerField(
        label="Opening stock",
        min_value=0,
        max_value=MAX_STOCK_CHANGE,
        initial=0,
        help_text=(
            "Units on hand now. Recorded in the stock history as received, "
            "with the note “Opening stock”. Later changes use Receive Stock "
            "or Stock Adjustment."
        ),
        error_messages={
            "required": "Enter the opening stock (0 if you have none yet).",
            "min_value": "Enter 0 or more.",
            "max_value": f"Enter at most {MAX_STOCK_CHANGE:,}.",
        },
    )


# --- Customer accounts -------------------------------------------------------------


class AccountReasonForm(forms.Form):
    """Enable a customer's account: the reason, recorded in the account history."""

    reason_label = "Reason for enabling"
    reason_help = (
        "Recorded in the customer's account history with your name. "
        f"At most {MAX_ACCOUNT_REASON_LENGTH} characters."
    )

    reason = forms.CharField(
        max_length=MAX_ACCOUNT_REASON_LENGTH,
        widget=forms.Textarea(attrs={"rows": 3}),
        # CharField strips spaces first, so a blank reason counts as missing.
        error_messages={"required": "Enter a reason. It is recorded in the account history."},
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["reason"].label = self.reason_label
        self.fields["reason"].help_text = self.reason_help


class DisableCustomerForm(AccountReasonForm):
    """Disable a customer's account: the reason, and whether to cancel their open orders."""

    reason_label = "Reason for disabling"
    reason_help = (
        "Recorded in the customer's account history with your name. If you also "
        "cancel their open orders, the customer sees it on each one as "
        f"“Cancelled by store: …”. At most {MAX_ACCOUNT_REASON_LENGTH} characters."
    )

    cancel_open_orders = forms.BooleanField(
        label="Also cancel these open orders (their stock goes back on the shelf)",
        required=False,
    )


# --- Staff accounts (the superuser) --------------------------------------------------

EMAIL_IN_USE = (
    "An account already has this email, so no new account was made and that account "
    "wasn't changed. Use a different email."
)


class StaffCreateForm(SignUpForm):
    """Add a staff account: first name, last name, email and password (twice).

    The password goes through the four validators. The account is saved by
    ``accounts.services.create_staff()``, never by this form, so it is
    always staff and never a superuser.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["email"].help_text = "Their login. It must not belong to any account yet."
        self.fields["email"].widget.attrs["autocomplete"] = "off"

    def clean_email(self) -> str:
        email = normalize_email(self.cleaned_data.get("email"))
        if User.objects.filter(email=email).exists():
            raise forms.ValidationError(EMAIL_IN_USE, code="email_in_use")
        return email

    def validate_unique(self):
        # clean_email() has already given the one, clearer message.
        pass
