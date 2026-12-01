from django import forms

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
