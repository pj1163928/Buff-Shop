from django.utils.cache import patch_vary_headers
from django.views.generic import ListView

from .forms import CatalogSearchForm
from .models import Product


def is_htmx_partial_request(request) -> bool:
    """An htmx request that wants only the results, not a history restore."""
    return (
        request.headers.get("HX-Request") == "true"
        and request.headers.get("HX-History-Restore-Request") != "true"
    )


class ProductListView(ListView):
    """The catalog at ``/``: active products sorted by name, 12 per page.

    Products come only from ``Product.objects.active()``, the shared
    active-products helper. Out-of-stock products are listed and labelled.

    ``?q=`` searches titles and descriptions and ``?category=<id>`` narrows to
    one category; pagination keeps both. The search form is a plain GET form.
    htmx upgrades it to live results: an htmx request gets only the results
    and, out of band, the live status line.
    """

    template_name = "catalog/index.html"
    partial_template_name = "catalog/_search_update.html"
    context_object_name = "products"
    paginate_by = 12

    def get(self, request, *args, **kwargs):
        self.form = CatalogSearchForm(request.GET)
        self.form.is_valid()  # invalid values are simply left out of cleaned_data
        response = super().get(request, *args, **kwargs)
        # The same URL answers with a page or a partial: caches must keep them apart.
        patch_vary_headers(response, ["HX-Request"])
        return response

    def get_queryset(self):
        search = self.form.cleaned_data.get("q", "")
        category = self.form.cleaned_data.get("category")
        products = Product.objects.active().search(search)
        if category is not None:
            products = products.filter(category=category)
        # "pk" breaks ties between equal titles, so pages never overlap or skip.
        return products.select_related("category").order_by("title", "pk")

    def get_template_names(self):
        if is_htmx_partial_request(self.request):
            return [self.partial_template_name]
        return [self.template_name]

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        search = self.form.cleaned_data.get("q", "")
        category = self.form.cleaned_data.get("category")
        context.update(
            # Shown unbound with the values actually used: an ignored value
            # (an unknown category) shows as "All categories", not as an error.
            search_form=CatalogSearchForm(initial={"q": search, "category": category}),
            search=search,
            selected_category=category,
            is_filtered=bool(search) or category is not None,
        )
        return context
