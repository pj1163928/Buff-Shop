"""Phase 12: catalog search and category filter, with and without htmx."""

import re
from unittest import mock

import pytest
from django.urls import reverse

from accounts.tests.factories import UserFactory
from catalog.forms import MAX_SEARCH_LENGTH
from catalog.models import Category, Product, ProductQuerySet
from catalog.tests.factories import ProductFactory

pytestmark = pytest.mark.django_db

URL = reverse("catalog:index")
HTMX = {"HTTP_HX_REQUEST": "true"}


def category(name):
    return Category.objects.get(name=name)


def titles(client, **params):
    response = client.get(URL, params)
    assert response.status_code == 200
    return [p.title for p in response.context["products"]]


# --- Matching -----------------------------------------------------------------------


def test_partial_word_matches_title(client):
    ProductFactory(title="Buff Hoodie – Medium")
    ProductFactory(title="Maroon Water Bottle")
    assert titles(client, q="hood") == ["Buff Hoodie – Medium"]


def test_description_matches(client):
    ProductFactory(title="Chemistry Lab Kit", description="Glassware and pipettes.")
    ProductFactory(title="Lab Safety Goggles", description="Anti-fog splash goggles.")
    assert titles(client, q="pipette") == ["Chemistry Lab Kit"]


@pytest.mark.parametrize("typed", ["hood", "HOOD", "Hood", "hOoDiE"])
def test_case_is_ignored(client, typed):
    ProductFactory(title="Buff Hoodie – Medium")
    assert titles(client, q=typed) == ["Buff Hoodie – Medium"]


def test_every_word_must_match_in_any_order_and_either_field(client):
    ProductFactory(title="Buff Hoodie – Medium", description="Maroon fleece hoodie.")
    ProductFactory(title="Buff Hoodie – Small", description="Maroon fleece hoodie.")
    ProductFactory(title="Buffs Logo T-Shirt – Medium", description="Grey cotton tee.")
    assert titles(client, q="medium hoodie") == ["Buff Hoodie – Medium"]
    # "maroon" only in the description, "medium" only in the title.
    assert titles(client, q="maroon medium") == ["Buff Hoodie – Medium"]
    assert titles(client, q="  hoodie   medium  ") == ["Buff Hoodie – Medium"]


def test_no_match_lists_nothing(client):
    ProductFactory(title="Buff Hoodie – Medium")
    assert titles(client, q="calculator") == []


@pytest.mark.parametrize("blank", ["", "   "])
def test_blank_search_lists_everything(client, blank):
    ProductFactory.create_batch(3)
    assert len(titles(client, q=blank)) == 3


@pytest.mark.parametrize("wildcard", ["%", "_", "100%"])
def test_sql_wildcards_are_matched_literally(client, wildcard):
    ProductFactory(title="Buff Hoodie", description="Fleece.")
    ProductFactory(title="Sale Mug", description="Now 100% off_season.")
    assert titles(client, q=wildcard) == ["Sale Mug"]


def test_out_of_stock_matches_are_included_and_labelled(client):
    ProductFactory(title="Buff Hoodie – Large", stock=0)
    response = client.get(URL, {"q": "hoodie"})
    assert [p.title for p in response.context["products"]] == ["Buff Hoodie – Large"]
    assert "Out of Stock" in response.content.decode()


def test_overlong_search_is_cut_to_the_limit(client):
    word = "a" * MAX_SEARCH_LENGTH
    ProductFactory(title="Short", description=word)
    response = client.get(URL, {"q": word + "zzz"})
    assert response.context["search"] == word
    assert [p.title for p in response.context["products"]] == ["Short"]
    assert f'maxlength="{MAX_SEARCH_LENGTH}"' in response.content.decode()


def test_search_queryset_method_narrows_any_queryset():
    ProductFactory(title="Buff Hoodie – Medium")
    ProductFactory(title="Buff Hoodie – XS", is_active=False)
    ProductFactory(title="Maroon Mug")
    everything = Product.objects.all()
    assert everything.search("").count() == 3
    assert sorted(p.title for p in everything.search("HOODIE")) == [
        "Buff Hoodie – Medium",
        "Buff Hoodie – XS",
    ]
    assert [p.title for p in Product.objects.active().search("hoodie")] == ["Buff Hoodie – Medium"]


# --- Inactive products and the shared helper ------------------------------------


def test_inactive_products_never_match(client):
    ProductFactory(title="Buff Hoodie – Medium")
    ProductFactory(title="Buff Hoodie – XS (discontinued)", is_active=False)
    lab = category("Lab Kit")
    ProductFactory(title="Old Lab Kit", category=lab, is_active=False)
    assert titles(client, q="hoodie") == ["Buff Hoodie – Medium"]
    assert titles(client, category=lab.pk) == []
    html = client.get(URL, {"q": "discontinued"}).content.decode()
    assert "Buff Hoodie – XS" not in html


def test_search_results_come_from_the_active_products_helper(client):
    """If the view filtered products itself, "Hidden Hoodie" would appear."""
    ProductFactory(title="Chosen Hoodie")
    ProductFactory(title="Hidden Hoodie")

    def only_chosen(self):
        return self.filter(title="Chosen Hoodie")

    with mock.patch.object(ProductQuerySet, "active", only_chosen):
        assert titles(client, q="hoodie") == ["Chosen Hoodie"]
        assert client.get(URL, {"q": "hoodie"}, **HTMX).context["products"][0].title == (
            "Chosen Hoodie"
        )


# --- Category filter -------------------------------------------------------------------


def test_category_filter_alone(client):
    ProductFactory(title="Chemistry Lab Kit", category=category("Lab Kit"))
    ProductFactory(title="Buff Hoodie", category=category("Merchandise"))
    assert titles(client, category=category("Lab Kit").pk) == ["Chemistry Lab Kit"]


def test_category_combines_with_search(client):
    ProductFactory(title="Maroon Lab Coat", category=category("Lab Kit"))
    ProductFactory(title="Maroon Water Bottle", category=category("Merchandise"))
    ProductFactory(title="Chemistry Lab Kit", category=category("Lab Kit"))
    assert titles(client, q="maroon", category=category("Lab Kit").pk) == ["Maroon Lab Coat"]


@pytest.mark.parametrize("bad", ["999999", "abc", "-1"])
def test_unknown_category_is_ignored_without_an_error(client, bad):
    ProductFactory(title="Chemistry Lab Kit", category=category("Lab Kit"))
    ProductFactory(title="Buff Hoodie", category=category("Merchandise"))
    response = client.get(URL, {"category": bad, "q": "kit"})
    html = response.content.decode()
    assert response.status_code == 200
    assert [p.title for p in response.context["products"]] == ["Chemistry Lab Kit"]
    assert "valid choice" not in html
    assert "aria-invalid" not in html
    assert '<option value="" selected>All categories</option>' in html


def test_category_list_offers_every_category_and_keeps_the_choice(client):
    lab = category("Lab Kit")
    html = client.get(URL, {"category": lab.pk}).content.decode()
    assert '<option value="">All categories</option>' in html
    assert f'<option value="{lab.pk}" selected>Lab Kit</option>' in html
    for name in ("Textbook", "Merchandise"):
        assert f">{name}</option>" in html


# --- Sorting and pagination --------------------------------------------------------


def test_results_are_sorted_by_name(client):
    for title in ["Kit C", "Kit A", "Kit B"]:
        ProductFactory(title=title)
    assert titles(client, q="kit") == ["Kit A", "Kit B", "Kit C"]


def test_pagination_keeps_search_and_category(client):
    lab = category("Lab Kit")
    for n in range(13):
        ProductFactory(title=f"Maroon Kit {n:02d}", category=lab)
    ProductFactory.create_batch(3, title="Maroon Mug", category=category("Merchandise"))
    ProductFactory.create_batch(3, title="Other Kit", category=lab)

    response = client.get(URL, {"q": "maroon", "category": lab.pk})
    html = response.content.decode()
    assert len(response.context["products"]) == 12
    assert "Page 1 of 2" in html
    next_link = re.search(r'<a href="([^"]+)" rel="next"', html).group(1)
    assert "q=maroon" in next_link and f"category={lab.pk}" in next_link and "page=2" in next_link

    page_two = client.get(next_link.replace("&amp;", "&"))
    assert [p.title for p in page_two.context["products"]] == ["Maroon Kit 12"]
    prev_link = re.search(r'<a href="([^"]+)" rel="prev"', page_two.content.decode()).group(1)
    assert "q=maroon" in prev_link and f"category={lab.pk}" in prev_link and "page=1" in prev_link


def test_unfiltered_page_links_are_unchanged(client):
    ProductFactory.create_batch(13)
    assert 'href="?page=2" rel="next"' in client.get(URL).content.decode()


# --- What the customer is told -------------------------------------------------------


def test_status_line_counts_matches_with_search_and_category(client):
    ProductFactory(title="Buff Hoodie – Medium", category=category("Merchandise"))
    ProductFactory(title="Buff Hoodie – Small", category=category("Merchandise"))
    html = client.get(URL, {"q": "hood", "category": category("Merchandise").pk}).content.decode()
    assert "Showing 1–2 of 2 products matching “hood” in Merchandise" in html


def test_no_matches_says_so_and_offers_to_clear(client):
    ProductFactory(title="Buff Hoodie")
    html = client.get(URL, {"q": "xyz", "category": category("Lab Kit").pk}).content.decode()
    assert "No products match “xyz” in Lab Kit." in html
    assert "No products match your search." in html
    assert f'<a href="{URL}" class="btn-outline">Clear search</a>' in html
    assert "No products are available right now." not in html


def test_empty_catalog_message_is_unchanged_without_a_search(client):
    html = client.get(URL).content.decode()
    assert "No products are available right now." in html
    assert "No products match" not in html


def test_search_text_is_escaped(client):
    html = client.get(URL, {"q": "<script>alert(1)</script>"}).content.decode()
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_add_to_cart_returns_to_the_same_search(client):
    client.force_login(UserFactory())
    ProductFactory(title="Buff Hoodie")
    html = client.get(URL, {"q": "hood", "category": ""}).content.decode()
    assert 'name="next" value="/?q=hood&amp;category="' in html


# --- Without JavaScript and with htmx --------------------------------------------


def test_form_is_a_plain_get_form_with_labelled_fields(client):
    html = client.get(URL).content.decode()
    form = re.search(r'<form method="get" action="/"[^>]*id="catalog-search"[^>]*>', html)
    assert form, "the search form must work as a plain GET submit"
    assert 'role="search"' in form.group(0)
    assert '<label for="id_q"' in html and "Search products" in html
    assert '<label for="id_category"' in html and "Category" in html
    assert 'type="search" name="q"' in html
    assert 'aria-describedby="id_q_helptext"' in html
    assert '<button type="submit" class="btn-primary">' in html


def test_form_is_upgraded_to_debounced_live_search(client):
    html = client.get(URL).content.decode()
    form = re.search(r'<form method="get"[^>]*id="catalog-search"[^>]*>', html).group(0)
    assert 'hx-get="/"' in form
    assert 'hx-target="#catalog-results"' in form
    assert "input changed delay:300ms from:#id_q" in form
    assert "change from:#id_category" in form
    assert 'hx-sync="this:replace"' in form
    assert 'hx-replace-url="true"' in form


def test_no_js_submit_shows_full_page_with_results_and_kept_values(client):
    ProductFactory(title="Buff Hoodie – Medium")
    ProductFactory(title="Maroon Mug")
    lab = category("Merchandise")
    response = client.get(URL, {"q": "hood", "category": lab.pk})
    html = response.content.decode()
    assert "<html" in html and "Shop the Buff Shop" in html
    assert "Buff Hoodie – Medium" in html and "Maroon Mug" not in html
    assert 'value="hood"' in html


def test_live_region_sits_outside_the_swapped_results(client):
    ProductFactory()
    html = client.get(URL).content.decode()
    status = html.index('<div id="catalog-status" role="status"')
    results = html.index('<div id="catalog-results">')
    assert status < results
    assert 'id="catalog-status"' not in html[results:]


def test_htmx_gets_results_and_live_status_only(client):
    ProductFactory(title="Buff Hoodie – Medium")
    ProductFactory(title="Maroon Mug")
    response = client.get(URL, {"q": "hood"}, **HTMX)
    html = response.content.decode()
    assert response.status_code == 200
    assert "<html" not in html and "catalog-search" not in html
    assert "Buff Hoodie – Medium" in html and "Maroon Mug" not in html
    assert '<div id="catalog-status" hx-swap-oob="innerHTML">' in html
    assert "Showing 1–1 of 1 product matching “hood”" in html


def test_htmx_no_matches_still_answers_200_with_the_message(client):
    response = client.get(URL, {"q": "xyz"}, **HTMX)
    html = response.content.decode()
    assert response.status_code == 200
    assert "No products match your search." in html
    assert "No products match “xyz”." in html


def test_htmx_history_restore_gets_the_full_page(client):
    response = client.get(URL, {"q": "hood"}, HTTP_HX_HISTORY_RESTORE_REQUEST="true", **HTMX)
    assert "<html" in response.content.decode()


@pytest.mark.parametrize("headers", [{}, HTMX])
def test_responses_vary_on_the_htmx_header(client, headers):
    response = client.get(URL, {"q": "hood"}, **headers)
    assert "HX-Request" in response.headers["Vary"]


def test_search_does_not_reset_to_a_stale_page(client):
    """The form never sends page, so a new search starts at page 1."""
    html = client.get(URL, {"page": 1}).content.decode()
    form = re.search(r'<form method="get".*?</form>', html, re.S).group(0)
    assert 'name="page"' not in form
