"""
Unit Tests for Encryption Utilities

Tests for:
1. Credential encryption/decryption
2. OAuth provider encryption/decryption
3. Key derivation
4. Sensitive value masking
5. Round-trip encryption
6. Error handling
"""
import pytest
import os
from unittest.mock import patch, PropertyMock
from cryptography.fernet import InvalidToken

from app.core.encryption import (
    derive_credential_key,
    encrypt_credential_data,
    decrypt_credential_data,
    encrypt_oauth_provider_value,
    decrypt_oauth_provider_value,
    mask_sensitive_value,
    settings as encryption_settings,
)


def _without_encryption_key():
    """Take the key away the way the CODE actually reads it.

    These tests cleared `os.environ` and expected a ValueError. That stopped
    working the day this module started reading `settings.ENCRYPTION_KEY` — a
    Settings instance built once at import, long before any test touches the
    environment — so the guard was never entered and the call simply succeeded.

    They did not fail loudly at that moment, because nothing ran them. Three
    tests went on naming a security guard they had stopped exercising, which is
    the failure mode a green suite cannot distinguish from working code.

    Patched on the CLASS, not the instance: `ENCRYPTION_KEY` is a computed
    property that resolves the secret on each read, so there is no instance
    attribute to overwrite — setting one raises "property has no deleter" on
    teardown.
    """
    return patch.object(
        type(encryption_settings),
        "ENCRYPTION_KEY",
        new_callable=PropertyMock,
        return_value="",
    )


# ============================================================================
# Test Fixtures
# ============================================================================

@pytest.fixture
def encryption_key():
    """Set up encryption key for tests"""
    original_key = os.environ.get("ENCRYPTION_KEY")
    test_key = "test_encryption_key_for_unit_tests_32chars_long_minimum"
    os.environ["ENCRYPTION_KEY"] = test_key

    yield test_key

    # Restore original key
    if original_key:
        os.environ["ENCRYPTION_KEY"] = original_key
    else:
        del os.environ["ENCRYPTION_KEY"]


@pytest.fixture
def sample_auth_data():
    """Sample authentication data"""
    return {
        "access_token": "example-token",
        "refresh_token": "ghr_refresh123",
        "expires_at": "2024-12-31T23:59:59Z",
        "scope": "repo user",
        "token_type": "bearer"
    }


@pytest.fixture
def sample_oauth_config():
    """Sample OAuth configuration"""
    return {
        "client_id": "Iv1.abc123xyz789",
        "client_secret": "dummy-secret",
        "source": "modulex"
    }


@pytest.fixture
def sample_organization_id():
    """Sample organization ID"""
    return "550e8400-e29b-41d4-a716-446655440000"


@pytest.fixture
def sample_credential_id():
    """Sample credential ID"""
    return "cred_abc123xyz789"


# ============================================================================
# Test: Key Derivation
# ============================================================================

def test_derive_credential_key_deterministic(encryption_key, sample_organization_id, sample_credential_id):
    """Test that key derivation is deterministic"""
    key1 = derive_credential_key(sample_organization_id, sample_credential_id)
    key2 = derive_credential_key(sample_organization_id, sample_credential_id)

    assert key1 == key2
    assert len(key1) == 32  # 32 bytes = 256 bits


def test_derive_credential_key_different_org(encryption_key, sample_credential_id):
    """Test that different organizations produce different keys"""
    org1 = "550e8400-e29b-41d4-a716-446655440000"
    org2 = "660e8400-e29b-41d4-a716-446655440001"

    key1 = derive_credential_key(org1, sample_credential_id)
    key2 = derive_credential_key(org2, sample_credential_id)

    assert key1 != key2


def test_derive_credential_key_different_credential(encryption_key, sample_organization_id):
    """Test that different credentials produce different keys"""
    cred1 = "cred_abc123"
    cred2 = "cred_xyz789"

    key1 = derive_credential_key(sample_organization_id, cred1)
    key2 = derive_credential_key(sample_organization_id, cred2)

    assert key1 != key2


def test_derive_credential_key_no_encryption_key():
    """Test that key derivation fails without ENCRYPTION_KEY"""
    with _without_encryption_key():
        with pytest.raises(ValueError, match="ENCRYPTION_KEY environment variable is required"):
            derive_credential_key("org_id", "cred_id")


# ============================================================================
# Test: Credential Encryption/Decryption
# ============================================================================

def test_encrypt_decrypt_credential_data_roundtrip(
    encryption_key,
    sample_organization_id,
    sample_credential_id,
    sample_auth_data
):
    """Test round-trip encryption and decryption"""
    # Encrypt
    encrypted = encrypt_credential_data(
        sample_organization_id,
        sample_credential_id,
        sample_auth_data
    )

    # Verify it's encrypted (should be base64 string)
    assert isinstance(encrypted, str)
    assert len(encrypted) > 0
    assert encrypted != str(sample_auth_data)

    # Decrypt
    decrypted = decrypt_credential_data(
        sample_organization_id,
        sample_credential_id,
        encrypted
    )

    # Verify data matches
    assert decrypted == sample_auth_data
    assert decrypted["access_token"] == sample_auth_data["access_token"]


def test_encrypt_credential_data_produces_different_output_with_different_org(
    encryption_key,
    sample_credential_id,
    sample_auth_data
):
    """Test that same data encrypted for different orgs produces different ciphertext"""
    org1 = "550e8400-e29b-41d4-a716-446655440000"
    org2 = "660e8400-e29b-41d4-a716-446655440001"

    encrypted1 = encrypt_credential_data(org1, sample_credential_id, sample_auth_data)
    encrypted2 = encrypt_credential_data(org2, sample_credential_id, sample_auth_data)

    assert encrypted1 != encrypted2


def test_decrypt_credential_data_with_wrong_org_fails(
    encryption_key,
    sample_credential_id,
    sample_auth_data
):
    """Test that decrypting with wrong org ID fails"""
    org1 = "550e8400-e29b-41d4-a716-446655440000"
    org2 = "660e8400-e29b-41d4-a716-446655440001"

    # Encrypt with org1
    encrypted = encrypt_credential_data(org1, sample_credential_id, sample_auth_data)

    # Try to decrypt with org2 - should fail
    with pytest.raises(Exception):  # Will raise InvalidToken or similar
        decrypt_credential_data(org2, sample_credential_id, encrypted)


def test_decrypt_credential_data_with_wrong_credential_fails(
    encryption_key,
    sample_organization_id,
    sample_auth_data
):
    """Test that decrypting with wrong credential ID fails"""
    cred1 = "cred_abc123"
    cred2 = "cred_xyz789"

    # Encrypt with cred1
    encrypted = encrypt_credential_data(sample_organization_id, cred1, sample_auth_data)

    # Try to decrypt with cred2 - should fail
    with pytest.raises(Exception):  # Will raise InvalidToken or similar
        decrypt_credential_data(sample_organization_id, cred2, encrypted)


def test_encrypt_credential_data_empty_dict(
    encryption_key,
    sample_organization_id,
    sample_credential_id
):
    """Test encrypting empty dictionary"""
    empty_data = {}

    encrypted = encrypt_credential_data(
        sample_organization_id,
        sample_credential_id,
        empty_data
    )

    decrypted = decrypt_credential_data(
        sample_organization_id,
        sample_credential_id,
        encrypted
    )

    assert decrypted == empty_data


def test_encrypt_credential_data_complex_nested_structure(
    encryption_key,
    sample_organization_id,
    sample_credential_id
):
    """Test encrypting complex nested data structure"""
    complex_data = {
        "tokens": {
            "access": "token123",
            "refresh": "refresh456"
        },
        "metadata": {
            "scopes": ["repo", "user", "admin"],
            "expires_in": 3600
        },
        "config": {
            "client_info": {
                "id": "client123",
                "name": "My App"
            }
        }
    }

    encrypted = encrypt_credential_data(
        sample_organization_id,
        sample_credential_id,
        complex_data
    )

    decrypted = decrypt_credential_data(
        sample_organization_id,
        sample_credential_id,
        encrypted
    )

    assert decrypted == complex_data
    assert decrypted["tokens"]["access"] == "token123"
    assert decrypted["metadata"]["scopes"] == ["repo", "user", "admin"]


# ============================================================================
# Test: OAuth Provider Encryption/Decryption
# ============================================================================

def test_encrypt_decrypt_oauth_provider_value_roundtrip(encryption_key):
    """Test OAuth provider value encryption round-trip"""
    original_value = "Iv1.abc123xyz789"

    # Encrypt
    encrypted = encrypt_oauth_provider_value(original_value)

    # Verify it's encrypted
    assert isinstance(encrypted, str)
    assert encrypted != original_value

    # Decrypt
    decrypted = decrypt_oauth_provider_value(encrypted)

    # Verify it matches
    assert decrypted == original_value


def test_encrypt_oauth_provider_value_deterministic(encryption_key):
    """Test that OAuth provider encryption is deterministic"""
    value = "secret_client_secret_123"

    # NOTE: Fernet includes timestamp, so this might not be deterministic
    # But key derivation should be
    encrypted1 = encrypt_oauth_provider_value(value)
    encrypted2 = encrypt_oauth_provider_value(value)

    # They may be different due to Fernet timestamp, but should decrypt to same value
    decrypted1 = decrypt_oauth_provider_value(encrypted1)
    decrypted2 = decrypt_oauth_provider_value(encrypted2)

    assert decrypted1 == value
    assert decrypted2 == value


def test_encrypt_oauth_provider_value_no_encryption_key():
    """Test OAuth provider encryption fails without ENCRYPTION_KEY"""
    with _without_encryption_key():
        with pytest.raises(ValueError, match="ENCRYPTION_KEY environment variable is required"):
            encrypt_oauth_provider_value("some_value")


def test_decrypt_oauth_provider_value_no_encryption_key():
    """Test OAuth provider decryption fails without ENCRYPTION_KEY"""
    with _without_encryption_key():
        with pytest.raises(ValueError, match="ENCRYPTION_KEY environment variable is required"):
            decrypt_oauth_provider_value("some_encrypted_value")


def test_decrypt_oauth_provider_value_invalid_data(encryption_key):
    """Test OAuth provider decryption with invalid data"""
    with pytest.raises(Exception):  # Will raise decryption error
        decrypt_oauth_provider_value("invalid_base64_data")


# ============================================================================
# Test: Sensitive Value Masking
# ============================================================================

def test_mask_sensitive_value_default_chars():
    """Keep four characters visible at each end."""
    value = "example-token"
    masked = mask_sensitive_value(value)

    assert masked == "exam***oken"
    assert len(masked) == 4 + 3 + 4


def test_mask_sensitive_value_custom_chars():
    """Test masking with custom visible chars"""
    value = "sk-1234567890abcdef"
    masked = mask_sensitive_value(value, visible_chars=3)

    assert masked == "sk-***def"


def test_mask_sensitive_value_long_token():
    """Test masking a long token"""
    value = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6IkpvaG4gRG9lIiwiaWF0IjoxNTE2MjM5MDIyfQ"
    masked = mask_sensitive_value(value, visible_chars=6)

    # Derived from the sample rather than transcribed from it. The literal here
    # was `OTAyMn`, a fragment of an EARLIER sample JWT — someone edited the
    # token above and the expectation stayed behind, which a base64 blob makes
    # impossible to notice by reading.
    assert masked.startswith(value[:6])
    assert masked.endswith(value[-6:])
    assert "***" in masked
    # The point of the masking: the middle is gone, not merely decorated.
    assert value[6:-6] not in masked


def test_mask_sensitive_value_short_string():
    """Test masking a very short string"""
    value = "abc"
    masked = mask_sensitive_value(value, visible_chars=4)

    # Too short to mask meaningfully
    assert masked == "***"


def test_mask_sensitive_value_empty_string():
    """Test masking empty string"""
    value = ""
    masked = mask_sensitive_value(value)

    assert masked == ""


def test_mask_sensitive_value_exactly_double_visible():
    """Test masking string that's exactly double the visible chars"""
    value = "12345678"  # 8 chars
    masked = mask_sensitive_value(value, visible_chars=4)

    # Should be masked since it's at the boundary
    assert masked == "1234***5678" or masked == "********"


# ============================================================================
# Test: Integration Tests
# ============================================================================

def test_full_credential_lifecycle(
    encryption_key,
    sample_organization_id,
    sample_credential_id
):
    """Test full lifecycle: create, encrypt, store, retrieve, decrypt, use"""
    # Simulate creating a credential
    original_data = {
        "access_token": "ghp_production_token_123",
        "refresh_token": "ghr_refresh_production_456",
        "expires_at": "2024-12-31T23:59:59Z",
        "scope": "repo admin",
        "token_type": "bearer"
    }

    # Encrypt for storage
    encrypted = encrypt_credential_data(
        sample_organization_id,
        sample_credential_id,
        original_data
    )

    # Simulate storing in database (just store the encrypted string)
    stored_encrypted_data = encrypted

    # Simulate retrieving from database and decrypting for use
    retrieved_data = decrypt_credential_data(
        sample_organization_id,
        sample_credential_id,
        stored_encrypted_data
    )

    # Verify we can use the decrypted data
    assert retrieved_data["access_token"] == original_data["access_token"]
    assert retrieved_data["refresh_token"] == original_data["refresh_token"]

    # Verify masking for display
    masked_token = mask_sensitive_value(retrieved_data["access_token"])
    assert "***" in masked_token
    assert masked_token != retrieved_data["access_token"]


def test_multiple_credentials_same_org(
    encryption_key,
    sample_organization_id
):
    """Test multiple credentials for same organization"""
    cred1_id = "cred_github_prod"
    cred2_id = "cred_github_dev"

    data1 = {"access_token": "token_prod_123"}
    data2 = {"access_token": "token_dev_456"}

    # Encrypt both
    encrypted1 = encrypt_credential_data(sample_organization_id, cred1_id, data1)
    encrypted2 = encrypt_credential_data(sample_organization_id, cred2_id, data2)

    # They should be different
    assert encrypted1 != encrypted2

    # Decrypt and verify
    decrypted1 = decrypt_credential_data(sample_organization_id, cred1_id, encrypted1)
    decrypted2 = decrypt_credential_data(sample_organization_id, cred2_id, encrypted2)

    assert decrypted1 == data1
    assert decrypted2 == data2


def test_credential_isolation_between_organizations(encryption_key):
    """Test that credentials are isolated between organizations"""
    org1 = "550e8400-e29b-41d4-a716-446655440000"
    org2 = "660e8400-e29b-41d4-a716-446655440001"
    cred_id = "cred_shared_name"

    data1 = {"access_token": "org1_token"}
    data2 = {"access_token": "org2_token"}

    # Encrypt for both orgs
    encrypted1 = encrypt_credential_data(org1, cred_id, data1)
    encrypted2 = encrypt_credential_data(org2, cred_id, data2)

    # Decrypt with correct org
    decrypted1 = decrypt_credential_data(org1, cred_id, encrypted1)
    decrypted2 = decrypt_credential_data(org2, cred_id, encrypted2)

    # Verify isolation
    assert decrypted1["access_token"] == "org1_token"
    assert decrypted2["access_token"] == "org2_token"

    # Attempting cross-org decryption should fail
    with pytest.raises(Exception):
        decrypt_credential_data(org1, cred_id, encrypted2)

    with pytest.raises(Exception):
        decrypt_credential_data(org2, cred_id, encrypted1)


# ============================================================================
# Test: Error Cases
# ============================================================================

def test_decrypt_with_corrupted_data(
    encryption_key,
    sample_organization_id,
    sample_credential_id
):
    """Test decryption with corrupted data"""
    with pytest.raises(Exception):
        decrypt_credential_data(
            sample_organization_id,
            sample_credential_id,
            "corrupted_invalid_base64_data"
        )


def test_decrypt_with_modified_ciphertext(
    encryption_key,
    sample_organization_id,
    sample_credential_id,
    sample_auth_data
):
    """Test that modified ciphertext is detected"""
    # Encrypt
    encrypted = encrypt_credential_data(
        sample_organization_id,
        sample_credential_id,
        sample_auth_data
    )

    # Modify the ciphertext (change one character)
    modified = encrypted[:-1] + ("a" if encrypted[-1] != "a" else "b")

    # Decryption should fail
    with pytest.raises(Exception):
        decrypt_credential_data(
            sample_organization_id,
            sample_credential_id,
            modified
        )
