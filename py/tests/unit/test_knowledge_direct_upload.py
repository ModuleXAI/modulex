"""Storage key and upload token checks."""
from __future__ import annotations

import uuid

import pytest

from app.core.config import settings


@pytest.fixture(autouse=True)
def _internal_secret():
    """Give the token helpers a stable HMAC secret; restore afterwards."""
    prev = settings.INTERNAL_API_SECRET
    settings.INTERNAL_API_SECRET = "unit-test-secret-0123456789abcdef"
    yield
    settings.INTERNAL_API_SECRET = prev


# ---------------------------------------------------------------- upload token

def test_upload_token_round_trip():
    from app.services.knowledge.upload_token import sign_upload_token, verify_upload_token

    payload = {
        "org_id": "o1", "knowledge_base_id": "k1", "document_id": "d1",
        "key": "o1/k1/d1/f.pdf", "filename": "f.pdf",
    }
    decoded = verify_upload_token(sign_upload_token(payload))
    assert decoded["org_id"] == "o1"
    assert decoded["key"] == "o1/k1/d1/f.pdf"
    assert decoded["v"] == 1
    assert "exp" in decoded


def test_upload_token_tamper_rejected():
    from app.services.knowledge.upload_token import (
        sign_upload_token, verify_upload_token, UploadTokenError,
    )

    token = sign_upload_token({"org_id": "o1"})
    encoded, signature = token.split(".", 1)
    tampered = encoded + "x." + signature  # mutate payload, keep the old signature
    with pytest.raises(UploadTokenError):
        verify_upload_token(tampered)


def test_upload_token_expiry_rejected():
    from app.services.knowledge.upload_token import (
        sign_upload_token, verify_upload_token, UploadTokenError,
    )

    with pytest.raises(UploadTokenError):
        verify_upload_token(sign_upload_token({"org_id": "o1"}, ttl_seconds=-1))


def test_upload_token_malformed_rejected():
    from app.services.knowledge.upload_token import verify_upload_token, UploadTokenError

    with pytest.raises(UploadTokenError):
        verify_upload_token("not-a-token")


def test_upload_token_requires_configured_secret():
    from app.services.knowledge.upload_token import sign_upload_token, UploadTokenError

    settings.INTERNAL_API_SECRET = ""
    with pytest.raises(UploadTokenError):
        sign_upload_token({"org_id": "o1"})


# --------------------------------------------------------- storage key minting

def test_build_storage_key_is_org_pinned_and_sanitized():
    from app.services.knowledge.document_service import build_document_storage_key

    key = build_document_storage_key("orgA", "kbB", "docC", "my file (v2).pdf")
    assert key == "orgA/kbB/docC/my_file__v2_.pdf"


def test_sanitize_filename_strips_path_and_defaults():
    from app.services.knowledge.document_service import sanitize_filename

    assert sanitize_filename("../../etc/passwd") == "passwd"
    assert sanitize_filename("") == "file"
