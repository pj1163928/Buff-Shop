from django import forms

from .images import prepare_product_image, validate_product_image
from .models import Category

MAX_SEARCH_LENGTH = 100


class CatalogSearchForm(forms.Form):
    """The catalog's search box and category filter (a GET form).

    Both fields are optional. A value that isn't valid (an unknown category)
    is left out of ``cleaned_data``, so the catalog simply isn't filtered by it.
    """

    q = forms.CharField(
        label="Search products",
        required=False,
        help_text="Words from a product's name or description, e.g. “hood”.",
        widget=forms.SearchInput(
            attrs={
                "maxlength": MAX_SEARCH_LENGTH,
                "autocomplete": "off",
                "spellcheck": "false",
            }
        ),
    )
    category = forms.ModelChoiceField(
        label="Category",
        queryset=Category.objects.all(),
        required=False,
        empty_label="All categories",
    )

    def clean_q(self) -> str:
        """Trimmed (by CharField) and cut to ``MAX_SEARCH_LENGTH`` characters."""
        return self.cleaned_data["q"][:MAX_SEARCH_LENGTH]


class ProductImageField(forms.FileField):
    """A product photo upload: checked, then turned into the one copy that is stored.

    ``validate_product_image()`` checks the upload (JPEG, PNG or WebP, at most
    5 MB and 40 megapixels); ``prepare_product_image()`` decodes it fully and
    returns the resized, re-compressed copy, so ``cleaned_data`` never holds the
    original. Both run while the form is validated, before any transaction.

    Used instead of Django's ``ImageField`` form field, whose own check runs
    first and gives a vaguer message that doesn't name the allowed formats.
    The dashboard product forms and ``/admin/`` both use it.
    """

    widget = forms.FileInput(attrs={"accept": "image/jpeg,image/png,image/webp"})

    def to_python(self, data):
        upload = super().to_python(data)
        if upload is None:
            return None
        validate_product_image(upload)
        return prepare_product_image(upload)
