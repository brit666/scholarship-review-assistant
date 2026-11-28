"""Static rules for the separate frontend (CLAUDE.md sections 13 and 17)."""

import re
from pathlib import Path

FRONTEND = Path(__file__).parents[2] / "frontend"
PAGES = sorted(FRONTEND.glob("*.html"))
EXPECTED = {"index", "applicant", "reviewer", "committee", "admin", "public"}


def js_files():
    return sorted((FRONTEND / "js").glob("*.js"))


def test_every_screen_exists():
    assert EXPECTED <= {p.stem for p in PAGES}


def test_no_innerhtml_or_other_html_injection_sinks():
    sinks = re.compile(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(|new Function|dangerouslySet")
    for f in js_files():
        assert not sinks.search(f.read_text(encoding="utf-8")), f.name


def test_pages_have_no_inline_script_style_or_handlers():
    for p in PAGES:
        html = p.read_text(encoding="utf-8")
        assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html), f"inline script in {p.name}"
        assert "<style" not in html and ' style="' not in html, p.name
        assert not re.search(r"\son[a-z]+=", html), f"inline handler in {p.name}"


def test_config_js_loads_before_modules_and_pages_are_accessible():
    for p in PAGES:
        html = p.read_text(encoding="utf-8")
        assert html.index('src="config.js"') < html.index('type="module"'), p.name
        assert '<html lang="en">' in html and 'charset="utf-8"' in html and 'name="viewport"' in html
        assert 'id="status"' in html and 'aria-live="polite"' in html
        for inp in re.findall(r"<input[^>]*>", html):
            if 'type="checkbox"' in inp:
                continue
            assert 'id="' in inp, f"{p.name}: input without id/label: {inp}"


def test_every_form_control_has_a_label():
    for p in PAGES:
        html = p.read_text(encoding="utf-8")
        ids = set(re.findall(r'<(?:input|select|textarea)[^>]*\bid="([^"]+)"', html))
        labelled = set(re.findall(r'<label for="([^"]+)"', html))
        assert ids <= labelled, (p.name, ids - labelled)


def test_api_address_is_only_read_in_api_js_and_set_in_config_js():
    for f in js_files():
        text = f.read_text(encoding="utf-8")
        if f.name != "api.js":
            assert "API_BASE_URL" not in text and "fetch(" not in text, f.name
    assert "API_BASE_URL" in (FRONTEND / "config.js").read_text(encoding="utf-8")


def test_token_lives_in_session_storage_only():
    for f in js_files():
        text = f.read_text(encoding="utf-8")
        assert "localStorage" not in text and "document.cookie" not in text, f.name
    assert "sessionStorage" in (FRONTEND / "js" / "api.js").read_text(encoding="utf-8")


def test_bangla_capable_font_stack_and_mobile_layout():
    css = (FRONTEND / "css" / "style.css").read_text(encoding="utf-8")
    assert "Noto Sans Bengali" in css and "@media" in css
