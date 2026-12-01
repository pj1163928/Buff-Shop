"""The camera scanner's library is pinned, checked, licensed and served from this site."""

import base64
import hashlib
import re

from django.conf import settings

ZXING_DIR = settings.BASE_DIR / "static" / "vendor" / "zxing"
ZXING_FILE = ZXING_DIR / "zxing-browser-0.2.1.min.js"
# SHA-256 of umd/zxing-browser.min.js from the npm tarball @zxing/browser-0.2.1.tgz,
# whose SHA-512 matched the registry's published "integrity" value when downloaded
# (sha512-92pVfVDUXbc15xu9vIEmhNyqIEASMEkDF92CwT6T+7sg2EHXJRktH9CQKoQSXe51UtbNsj+Fm09H/JBWHMs/Sw==).
ZXING_SHA256 = "066bc34edfcdd4a33f0964aeec967752a0dea1ccaf36e58e319ac9fcb5070f6a"
PICKUP_TEMPLATE = settings.BASE_DIR / "templates" / "dashboard" / "pickup.html"


def test_vendored_scanner_is_the_exact_pinned_release():
    assert hashlib.sha256(ZXING_FILE.read_bytes()).hexdigest() == ZXING_SHA256
    # The only file in the folder that runs: no second copy or source map.
    scripts = sorted(p.name for p in ZXING_DIR.iterdir() if p.suffix in {".js", ".map", ".wasm"})
    assert scripts == [ZXING_FILE.name]


def test_vendored_scanner_is_self_contained():
    content = ZXING_FILE.read_text(encoding="utf-8")
    assert ".ZXingBrowser={}" in content  # the UMD global the page script uses
    assert "BrowserQRCodeReader" in content and "decodeFromConstraints" in content
    # It bundles @zxing/library, so no other file or CDN is needed.
    assert "@zxing/library" not in content and "cdn" not in content.lower()


def test_both_licences_are_kept_beside_it():
    browser = (ZXING_DIR / "LICENSE").read_text(encoding="utf-8")
    library = (ZXING_DIR / "LICENSE-zxing-library").read_text(encoding="utf-8")
    assert browser.startswith("MIT License") and "ZXing for JS" in browser
    assert "Apache License" in library and "Version 2.0, January 2004" in library


def test_page_loads_it_with_a_matching_integrity_hash():
    template = PICKUP_TEMPLATE.read_text(encoding="utf-8")
    sri = re.search(
        r"vendor/zxing/zxing-browser-0\.2\.1\.min\.js' %\}\" integrity=\"(sha384-[^\"]+)\" defer",
        template,
    )
    assert sri, "the pickup page loads the pinned file with an integrity hash"
    digest = base64.b64encode(hashlib.sha384(ZXING_FILE.read_bytes()).digest()).decode()
    assert sri.group(1) == f"sha384-{digest}"
