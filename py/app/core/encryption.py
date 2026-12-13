"""
Encryption Utilities for ModuleX

This module provides encryption utilities for:
1. Organization credentials (credential system)
2. OAuth provider credentials (credential system)
"""
import base64
import json
from typing import Dict, Any
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.backends import default_backend
import uuid

from .config import settings


# ============================================================================
# CREDENTIAL SYSTEM ENCRYPTION
# ============================================================================

def oauth_state_cipher(state: str) -> Fernet:
    """Bind each pending consent to its state and this installation."""
    if not settings.ENCRYPTION_KEY or not state or len(state) > 512:
        raise ValueError("Invalid local OAuth state")
    key = HKDF(
        algorithm=hashes.SHA256(), length=32, salt=None,
        info=b"modulex:oauth-state:v1:" + state.encode("utf-8"),
    ).derive(settings.ENCRYPTION_KEY.encode("utf-8"))
    return Fernet(base64.urlsafe_b64encode(key))


def derive_credential_key(organization_id: str, credential_id: uuid.UUID) -> bytes:
    """
    Derive encryption key for specific credential using HKDF.

    This creates a unique key for each credential based on:
    - Master encryption key (from environment)
    - Organization ID
    - Credential ID

    Args:
        organization_id: Organization UUID (as string)
        credential_id: Credential UUID

    Returns:
        32-byte encryption key

    Raises:
        ValueError: If ENCRYPTION_KEY is not set
    """
    if not settings.ENCRYPTION_KEY:
        raise ValueError("ENCRYPTION_KEY environment variable is required")

    # Create deterministic key derivation (convert UUID to string)
    info = f"org:{organization_id}:cred:{str(credential_id)}".encode()

    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=None,  # No salt for deterministic derivation
        info=info,
        backend=default_backend()
    )

    # Derive key from master key
    master_key = settings.ENCRYPTION_KEY.encode()
    derived_key = hkdf.derive(master_key)

    return derived_key


def encrypt_credential_data(
    organization_id: str,
    credential_id: uuid.UUID,
    data: Dict[str, Any]
) -> str:
    """
    Encrypt credential data (auth_data or oauth_config).

    Args:
        organization_id: Organization UUID (as string)
        credential_id: Credential UUID
        data: Dictionary to encrypt

    Returns:
        Base64-encoded encrypted string

    Raises:
        ValueError: If ENCRYPTION_KEY is not set

    Example:
        >>> auth_data = {"access_token": "ghp_abc123", "refresh_token": "ghr_xyz456"}
        >>> encrypted = encrypt_credential_data(org_id, cred_id, auth_data)
    """
    # Derive credential-specific key
    key = derive_credential_key(organization_id, credential_id)

    # Create Fernet cipher
    fernet_key = base64.urlsafe_b64encode(key)
    f = Fernet(fernet_key)

    # Convert dict to JSON and encrypt
    json_data = json.dumps(data)
    encrypted = f.encrypt(json_data.encode())

    # Return base64-encoded string
    return base64.urlsafe_b64encode(encrypted).decode()


def decrypt_credential_data(
    organization_id: str,
    credential_id: uuid.UUID,
    encrypted_data: str
) -> Dict[str, Any]:
    """
    Decrypt credential data.

    Args:
        organization_id: Organization UUID (as string)
        credential_id: Credential UUID
        encrypted_data: Base64-encoded encrypted string

    Returns:
        Decrypted dictionary

    Raises:
        ValueError: If ENCRYPTION_KEY is not set or decryption fails

    Example:
        >>> decrypted = decrypt_credential_data(org_id, cred_id, encrypted_str)
        >>> print(decrypted["access_token"])
    """
    # Derive credential-specific key
    key = derive_credential_key(organization_id, credential_id)

    # Create Fernet cipher
    fernet_key = base64.urlsafe_b64encode(key)
    f = Fernet(fernet_key)

    # Decode and decrypt
    encrypted_bytes = base64.urlsafe_b64decode(encrypted_data.encode())
    decrypted = f.decrypt(encrypted_bytes)

    # Parse JSON and return
    return json.loads(decrypted.decode())


def encrypt_oauth_provider_value(value: str) -> str:
    """
    Encrypt OAuth provider credentials (client_id, client_secret).

    Uses master encryption key only (not org/credential-specific).
    Uses random salt per encryption for SOC2/HIPAA compliance.

    Format: base64(salt + encrypted_data)
    - Salt: 16 bytes (random, prepended to output)
    - Encrypted: Fernet encrypted data

    Args:
        value: String to encrypt (e.g., client_id or client_secret)

    Returns:
        Base64-encoded encrypted string (includes salt)

    Raises:
        ValueError: If ENCRYPTION_KEY is not set
    """
    import os as _os

    if not settings.ENCRYPTION_KEY:
        raise ValueError("ENCRYPTION_KEY environment variable is required")

    # Generate random salt for each encryption (SOC2 CC6.1 compliance)
    salt = _os.urandom(16)

    # Use master key with random salt
    password = f"{settings.ENCRYPTION_KEY}:oauth_provider".encode()

    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=100000,
    )
    key = base64.urlsafe_b64encode(kdf.derive(password))

    # Encrypt
    f = Fernet(key)
    encrypted = f.encrypt(value.encode())

    # Prepend salt to encrypted data (salt || ciphertext)
    combined = salt + encrypted

    return base64.urlsafe_b64encode(combined).decode()


def decrypt_oauth_provider_value(encrypted_value: str) -> str:
    """
    Decrypt OAuth provider credentials.

    Supports both:
    - New format (v2): Random salt prepended (salt || ciphertext)
    - Legacy format (v1): Static salt (backward compatible)

    Args:
        encrypted_value: Base64-encoded encrypted string

    Returns:
        Decrypted string

    Raises:
        ValueError: If ENCRYPTION_KEY is not set or decryption fails
    """
    if not settings.ENCRYPTION_KEY:
        raise ValueError("ENCRYPTION_KEY environment variable is required")

    password = f"{settings.ENCRYPTION_KEY}:oauth_provider".encode()

    # Decode the encrypted data
    combined_data = base64.urlsafe_b64decode(encrypted_value.encode())

    # Try new format first (salt prepended, 16 bytes)
    # New format: first 16 bytes are salt, rest is Fernet ciphertext
    if len(combined_data) > 16:
        potential_salt = combined_data[:16]
        potential_ciphertext = combined_data[16:]

        try:
            kdf = PBKDF2HMAC(
                algorithm=hashes.SHA256(),
                length=32,
                salt=potential_salt,
                iterations=100000,
            )
            key = base64.urlsafe_b64encode(kdf.derive(password))
            f = Fernet(key)
            decrypted = f.decrypt(potential_ciphertext)
            return decrypted.decode()
        except Exception:
            # If new format fails, try legacy format
            pass

    # Legacy format: static salt (backward compatibility)
    legacy_salt = b"oauth_prov_salt1"
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=legacy_salt,
        iterations=100000,
    )
    key = base64.urlsafe_b64encode(kdf.derive(password))

    f = Fernet(key)
    decrypted = f.decrypt(combined_data)

    return decrypted.decode()


def mask_sensitive_value(value: str, visible_chars: int = 4) -> str:
    """
    Mask sensitive value for display.

    Shows only first and last N characters, masks the middle.

    Args:
        value: Sensitive string to mask
        visible_chars: Number of characters to show at start/end

    Returns:
        Masked string

    Example:
        >>> mask_sensitive_value("ghp_abc123xyz789", visible_chars=4)
        'ghp_***xyz789'

        >>> mask_sensitive_value("sk-1234567890abcdef", visible_chars=3)
        'sk-***def'
    """
    if not value:
        return ""

    if len(value) <= (visible_chars * 2):
        # Too short to mask meaningfully
        return "*" * len(value)

    # Show first N and last N characters
    start = value[:visible_chars]
    end = value[-visible_chars:]

    return f"{start}***{end}"
