"""Serve-endpoint invariants (Phase 2d) — the READ side of the cross-tenant IDOR class.

Pins:
  * a key belonging to ANOTHER org is indistinguishable from a missing file (both 404), and the
    existence check itself is org-pinned;
  * stored bytes are neutralized against stored-XSS: nosniff always, HTML downgraded and attached,
    JS/CSS/XML forced to octet-stream + attachment, SVG served only under a locking CSP sandbox.
"""
from __future__ import annotations

import uuid

import pytest
from fastapi import HTTPException

from app.api.storage import _content_disposition, _neutralize, serve_object

_ORG = str(uuid.uuid4())


# ------------------------------------------------------------------ non-ASCII display names

def test_a_non_latin1_name_can_be_encoded_as_a_header_at_all():
    """The whole point: header values are Latin-1, so the raw name used to raise at response
    construction and turn a good file into a 500."""
    value = _content_disposition("inline", "fikirlerin_tartisılmasi.md")

    value.encode("latin-1")  # must not raise
    assert "filename*=UTF-8''" in value
    assert "%C4%B1" in value, "the real name survives, percent-encoded"


def test_the_ascii_fallback_keeps_the_readable_part_of_the_name():
    value = _content_disposition("attachment", "fikirlerin_tartisılmasi.md")

    assert 'filename="fikirlerin_tartislmasi.md"' in value


def test_a_fully_non_ascii_name_falls_back_to_download():
    value = _content_disposition("inline", "日本語")

    assert 'filename="download"' in value


def test_a_trailing_backslash_cannot_swallow_the_utf8_parameter():
    """A backslash is the quoted-pair escape: 'a\\' would escape the closing quote, so the
    filename* parameter this function exists to deliver ends up inside the fallback string."""
    value = _content_disposition("inline", "report\\")

    assert value.startswith('inline; filename="report"; '), value
    assert "filename*=UTF-8''report%5C" in value


def test_a_non_latin1_content_type_does_not_reintroduce_the_500():
    """The media type is client-supplied too and Starlette encodes it the same way — fixing only
    Content-Disposition would leave the identical crash one line away."""
    ctype, headers = _neutralize("image/pngı", "pic.png")

    ctype.encode("latin-1")
    assert ctype == "application/octet-stream"
    assert headers["X-Content-Type-Options"] == "nosniff"


def test_quotes_and_control_characters_cannot_escape_the_header():
    """original_name is client-supplied; a CR/LF in the ASCII half would be header injection."""
    value = _content_disposition("inline", 'ev"il\r\nSet-Cookie: a=b.md')

    assert "\r" not in value and "\n" not in value
    assert value.count('"') == 2, "exactly the pair around the fallback"


def test_every_disposition_site_carries_the_utf8_form():
    for declared in ("text/html", "text/css", "image/svg+xml", "image/png"):
        _, headers = _neutralize(declared, "tartisılmasi.md")
        assert "filename*=UTF-8''" in headers["Content-Disposition"], declared
        headers["Content-Disposition"].encode("latin-1")


# ------------------------------------------------------------------ neutralization

def test_nosniff_is_always_set():
    for declared in ("application/pdf", "image/png", "text/html", "text/css", "image/svg+xml"):
        _, headers = _neutralize(declared, "f")
        assert headers["X-Content-Type-Options"] == "nosniff"


def test_html_is_downgraded_and_attached():
    ctype, headers = _neutralize("text/html", "evil.html")
    assert ctype.startswith("text/plain"), "HTML must never be served as a renderable document"
    assert headers["Content-Disposition"].startswith("attachment")


def test_scriptable_types_become_octet_stream_attachment():
    for declared in ("application/javascript", "text/javascript", "text/css", "application/xml"):
        ctype, headers = _neutralize(declared, "x")
        assert ctype == "application/octet-stream", declared
        assert headers["Content-Disposition"].startswith("attachment"), declared


def test_svg_is_served_under_a_locking_csp_sandbox():
    """SVG can carry script, so it must never be a bare inline image."""
    ctype, headers = _neutralize("image/svg+xml", "logo.svg")
    assert ctype == "image/svg+xml"
    csp = headers["Content-Security-Policy"]
    assert "default-src 'none'" in csp and "sandbox" in csp


def test_benign_type_is_served_inline_unchanged():
    ctype, headers = _neutralize("image/png", "pic.png")
    assert ctype == "image/png"
    assert headers["Content-Disposition"].startswith("inline")


def test_charset_parameter_is_ignored_when_classifying():
    ctype, _ = _neutralize("text/html; charset=utf-8", "e.html")
    assert ctype.startswith("text/plain"), "a charset parameter must not bypass the HTML rule"


def test_unknown_type_defaults_to_octet_stream():
    ctype, _ = _neutralize("", "blob.bin")
    assert ctype == "application/octet-stream"


# ------------------------------------------------------------------ read-side tenancy

class _Auth:
    def __init__(self, org):
        self.current_organization_id = org
        self.user_id = str(uuid.uuid4())


class _Result:
    def __init__(self, value=None):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


class _FakeDB:
    def __init__(self, value=None):
        self._value = value
        self.executed = 0

    async def execute(self, *a, **k):
        self.executed += 1
        return _Result(self._value)


async def test_foreign_org_key_is_404_not_403():
    """Another org's key must be indistinguishable from a missing file (no existence oracle)."""
    foreign_key = f"{uuid.uuid4()}/{uuid.uuid4()}/secret.pdf"
    db = _FakeDB(None)
    with pytest.raises(HTTPException) as excinfo:
        await serve_object(key=foreign_key, current_user=_Auth(_ORG), db=db)
    assert excinfo.value.status_code == 404
    assert db.executed == 0, "must reject on the key prefix before touching the database"


async def test_own_org_key_without_a_live_row_is_404():
    own_key = f"{_ORG}/{uuid.uuid4()}/gone.pdf"
    db = _FakeDB(None)  # org-pinned lookup finds nothing
    with pytest.raises(HTTPException) as excinfo:
        await serve_object(key=own_key, current_user=_Auth(_ORG), db=db)
    assert excinfo.value.status_code == 404
    assert db.executed == 1, "existence must be checked org-pinned"


async def test_missing_org_context_is_rejected():
    db = _FakeDB(None)
    with pytest.raises(HTTPException) as excinfo:
        await serve_object(key="a/b/c.pdf", current_user=_Auth(None), db=db)
    assert excinfo.value.status_code == 400


@pytest.mark.parametrize(("content_type", "rendered_type", "mode"), [
    ("text/html", "text/plain", "attachment"),
    ("text/javascript", "application/octet-stream", "attachment"),
    ("image/svg+xml", "image/svg+xml", "inline"),
    ("image/png", "image/png", "inline"),
    ("application/x-unrecognized", "application/octet-stream", "attachment"),
])
async def test_large_download_keeps_same_origin_and_content_policy(monkeypatch, content_type, rendered_type, mode):
    from types import SimpleNamespace
    import app.api.storage as storage_module

    class Backend:
        async def chunks(self, key):
            assert key == row.key
            for _ in range(6):
                yield b"a" * 1048576

    monkeypatch.setattr(storage_module, "get_files_storage_backend", Backend)
    row = SimpleNamespace(key=f"{_ORG}/{uuid.uuid4()}/file", original_name="çizim", content_type=content_type,
                          size=6 * 1048576)
    response = await serve_object(key=row.key, current_user=_Auth(_ORG), db=_FakeDB(row))
    assert response.status_code == 200 and "location" not in response.headers
    assert response.headers["content-type"].split(";")[0] == rendered_type
    assert response.headers["content-disposition"].startswith(mode + ";")
    assert "filename*=UTF-8''" in response.headers["content-disposition"]
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "no-store" in response.headers["cache-control"]
    if rendered_type == "image/svg+xml":
        assert "sandbox" in response.headers["content-security-policy"]
    assert [len(part) async for part in response.body_iterator] == [1048576] * 6
