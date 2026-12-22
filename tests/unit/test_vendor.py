import hashlib
import re
from pathlib import Path

VENDOR_DIR = Path(__file__).parents[2] / "app" / "web" / "static" / "vendor"


def test_htmx_matches_recorded_sha256():
    notes = (VENDOR_DIR / "VENDOR.md").read_text(encoding="utf-8")
    match = re.search(r"SHA-256 of htmx\.min\.js: ([0-9a-f]{64})", notes)
    assert match, "VENDOR.md must record the SHA-256 of htmx.min.js"
    # Raw bytes: a line-ending conversion on checkout would change the hash
    actual = hashlib.sha256((VENDOR_DIR / "htmx.min.js").read_bytes()).hexdigest()
    assert actual == match.group(1)


def test_htmx_version_is_recorded():
    notes = (VENDOR_DIR / "VENDOR.md").read_text(encoding="utf-8")
    version = re.search(r"Version: (\d+\.\d+\.\d+)", notes).group(1)
    assert version.startswith("2.")
    assert f"htmx.org-{version}.tgz" in notes
    # The file announces its own version
    source = (VENDOR_DIR / "htmx.min.js").read_text(encoding="utf-8")
    assert f'version:"{version}"' in source
