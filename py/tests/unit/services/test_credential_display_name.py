"""Unit tests for append_unique_suffix — the random suffix appended to AUTO-GENERATED
credential display names so two unnamed credentials for the same integration don't collide.

Format is slug-style: whitespace in the base becomes hyphens and a 12-hex tag is
hyphen-appended, e.g. 'Github API Key' -> 'Github-API-Key-a3f9c2ba19bd'.
"""
import re

from app.services.credential_service import append_unique_suffix

# Greedy base capture, then "-<12 hex>" tail.
_SUFFIX = re.compile(r"^(.+)-([0-9a-f]{12})$")


def test_format_is_slug_plus_hex_suffix():
    out = append_unique_suffix("Github API Key")
    assert out.startswith("Github-API-Key-"), out
    m = _SUFFIX.match(out)
    assert m is not None, out
    assert m.group(1) == "Github-API-Key"


def test_spaces_become_hyphens_and_casing_preserved():
    cases = {
        "Firecrawl API Key": "Firecrawl-API-Key",
        "Openai OAuth2": "Openai-OAuth2",
        "Tavily Custom Credential": "Tavily-Custom-Credential",
        "x": "x",
    }
    for base, slug in cases.items():
        out = append_unique_suffix(base)
        assert out.startswith(slug + "-"), out
        assert _SUFFIX.match(out).group(1) == slug


def test_no_parentheses_or_spaces_in_output():
    out = append_unique_suffix("Github API Key")
    assert "(" not in out and ")" not in out and " " not in out


def test_suffix_uses_fresh_random_bits_for_each_name(monkeypatch):
    import uuid
    values = iter(uuid.UUID(int=i << 80) for i in range(1000))
    monkeypatch.setattr("app.services.credential_service.uuid.uuid4", lambda: next(values))
    names = {append_unique_suffix("Slack Bearer Token") for _ in range(1000)}
    assert len(names) == 1000
    assert "Slack-Bearer-Token-000000000001" in names
