"""
API Key Generation and Verification Utilities

Security features:
- Cryptographically secure random generation (256-bit entropy)
- Pepper + hash storage (SHA-256)
- Constant-time comparison to prevent timing attacks

WARNING: NEVER use Python's `random` module for key generation.
         Always use `secrets` module for cryptographic operations.
"""
import secrets
import hashlib
import hmac
import logging
from typing import Tuple

from .config import settings

logger = logging.getLogger(__name__)

# Prefix for all ModuleX user API keys
API_KEY_PREFIX = "mx_live_"
MCP_SERVER_KEY_PREFIX = "mx_mcp_"
MCP_SERVER_KEY_HASH_VERSION = 1
_MCP_SERVER_KEY_HASH_DOMAIN = b"mcp-server-key:v1\x00"

# Base62 charset for URL-safe, readable keys
# No special characters = no URL encoding needed, no copy-paste issues
BASE62_CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"


def _get_pepper() -> bytes:
    """
    Get API key pepper from settings.

    The pepper is a secret value that's added to keys before hashing.
    It provides an additional layer of security:
    - Even if database is compromised, hashes can't be cracked without pepper
    - Rainbow table attacks are impossible

    Raises:
        ValueError: If API_KEY_PEPPER is not configured
    """
    pepper = settings.API_KEY_PEPPER
    if not pepper:
        logger.error("[api_key] API_KEY_PEPPER not configured!")
        raise ValueError(
            "API_KEY_PEPPER environment variable is required. "
            "Generate a secure random string (64+ chars) and set it."
        )
    return pepper.encode('utf-8')


def _int_to_base62(num: int) -> str:
    """Convert an integer to Base62 string"""
    if num == 0:
        return BASE62_CHARSET[0]

    result = []
    while num > 0:
        result.append(BASE62_CHARSET[num % 62])
        num //= 62

    return ''.join(reversed(result))


def generate_api_key() -> Tuple[str, str, str]:
    """
    Generate a new API key.

    Uses Python's `secrets` module which provides:
    - Cryptographically secure random bytes
    - OS-level entropy sources (urandom)
    - Suitable for security-sensitive operations

    Returns:
        Tuple of (full_key, key_hash, key_hint):
        - full_key: Complete API key to show user ONCE (mx_live_...)
        - key_hash: SHA-256 hash to store in database
        - key_hint: First 8 chars of random part for identification

    Security Notes:
        - 256-bit entropy (32 bytes) provides 2^256 possible combinations
        - Base62 encoding creates ~43 character random string
        - Brute force attack is computationally infeasible
    """
    # Generate 32 bytes (256 bits) of cryptographically secure random data
    # This is the industry standard for API keys (same as Stripe, GitHub, etc.)
    random_bytes = secrets.token_bytes(32)

    # Convert bytes to integer for Base62 conversion
    random_int = int.from_bytes(random_bytes, 'big')

    # Convert to Base62 string
    random_part = _int_to_base62(random_int)

    # Pad to ensure minimum length (typically ~43 chars from 32 bytes)
    # This handles edge cases where the random number is small
    while len(random_part) < 43:
        random_part = BASE62_CHARSET[0] + random_part

    # Build full key with prefix
    full_key = f"{API_KEY_PREFIX}{random_part}"

    # Create hash with pepper for storage
    key_hash = hash_api_key(full_key)

    # Extract hint (first 8 chars of random part for identification)
    key_hint = random_part[:8]

    logger.debug(f"[api_key] Generated new key with hint: {key_hint}...")

    return full_key, key_hash, key_hint


def generate_mcp_server_key() -> Tuple[str, str, str]:
    """Generate a one-time-visible key for exactly one logical MCP server."""
    random_bytes = secrets.token_bytes(32)
    random_part = _int_to_base62(int.from_bytes(random_bytes, "big"))
    random_part = random_part.rjust(43, BASE62_CHARSET[0])
    full_key = f"{MCP_SERVER_KEY_PREFIX}{random_part}"
    return full_key, hash_mcp_server_key(full_key), random_part[:8]


def hash_api_key(api_key: str) -> str:
    """
    Hash an API key with pepper for secure storage.

    Uses SHA-256 which provides:
    - 256-bit output (64 hex chars)
    - Collision resistant
    - One-way function (irreversible)

    Args:
        api_key: The full API key (mx_live_...)

    Returns:
        Hex-encoded SHA-256 hash (64 characters)

    Security Notes:
        - Pepper is prepended before hashing
        - Even with database access, original key cannot be recovered
        - Same key always produces same hash (for verification)
    """
    pepper = _get_pepper()

    # Combine pepper + key and hash
    combined = pepper + api_key.encode('utf-8')
    return hashlib.sha256(combined).hexdigest()


def hash_mcp_server_key(api_key: str) -> str:
    """Hash a server key with an isolated credential-domain prefix."""
    pepper = _get_pepper()
    return hashlib.sha256(
        pepper + _MCP_SERVER_KEY_HASH_DOMAIN + api_key.encode("utf-8")
    ).hexdigest()


def verify_mcp_server_key(provided_key: str, stored_hash: str) -> bool:
    """Verify a server-scoped key without accepting general API-key formats."""
    if not is_valid_mcp_server_key_format(provided_key):
        return False
    try:
        return hmac.compare_digest(hash_mcp_server_key(provided_key), stored_hash)
    except ValueError:
        logger.error("[mcp_key] Server-key pepper is not configured")
        return False


def is_valid_mcp_server_key_format(api_key: str) -> bool:
    """Return whether a value has the fixed server-key wire format."""
    if not api_key or not api_key.startswith(MCP_SERVER_KEY_PREFIX):
        return False
    random_part = api_key[len(MCP_SERVER_KEY_PREFIX):]
    return len(random_part) == 43 and all(c in BASE62_CHARSET for c in random_part)


def verify_api_key(provided_key: str, stored_hash: str) -> bool:
    """
    Verify an API key against stored hash using constant-time comparison.

    CRITICAL: Uses hmac.compare_digest for timing-attack resistance.

    Timing Attack Explanation:
        Normal string comparison (==) exits early on first mismatch.
        By measuring response times, attackers can guess characters one by one.

        hmac.compare_digest always takes the same time regardless of
        where/if the strings differ, preventing this attack.

    Args:
        provided_key: The API key provided by user
        stored_hash: The hash stored in database

    Returns:
        True if key matches, False otherwise
    """
    # Validate prefix first (this is not secret, so timing doesn't matter)
    if not provided_key.startswith(API_KEY_PREFIX):
        logger.debug("[api_key] Verification failed: invalid prefix")
        return False

    try:
        # Hash the provided key with same pepper
        provided_hash = hash_api_key(provided_key)

        # Constant-time comparison to prevent timing attacks
        is_valid = hmac.compare_digest(provided_hash, stored_hash)

        if not is_valid:
            logger.debug("[api_key] Verification failed: hash mismatch")

        return is_valid

    except ValueError as e:
        # Pepper not configured
        logger.error(f"[api_key] Verification failed: {e}")
        return False


def extract_key_hint(api_key: str) -> str:
    """
    Extract the hint portion from an API key.

    The hint is the first 8 characters of the random part,
    used for identification without exposing the full key.

    Args:
        api_key: The full API key (mx_live_...)

    Returns:
        First 8 chars of random part, or empty string if invalid
    """
    if not api_key or not api_key.startswith(API_KEY_PREFIX):
        return ""

    random_part = api_key[len(API_KEY_PREFIX):]
    return random_part[:8] if len(random_part) >= 8 else random_part


def mask_api_key(api_key: str) -> str:
    """
    Mask an API key for safe display.

    Shows prefix + hint + asterisks to allow identification
    without exposing the secret part.

    Args:
        api_key: The full API key (mx_live_...)

    Returns:
        Masked key like "mx_live_2J9vK4xM********"
    """
    if not api_key or not api_key.startswith(API_KEY_PREFIX):
        return "****"

    hint = extract_key_hint(api_key)
    return f"{API_KEY_PREFIX}{hint}{'*' * 8}"


def is_valid_api_key_format(api_key: str) -> bool:
    """
    Check if a string looks like a valid API key format.

    This is a quick format check, NOT a security verification.
    Use verify_api_key() for actual authentication.

    Args:
        api_key: String to check

    Returns:
        True if format is valid (has prefix and sufficient length)
    """
    if not api_key:
        return False

    if not api_key.startswith(API_KEY_PREFIX):
        return False

    random_part = api_key[len(API_KEY_PREFIX):]

    # Should have at least 40 chars of random data
    if len(random_part) < 40:
        return False

    # Should only contain Base62 characters
    return all(c in BASE62_CHARSET for c in random_part)
