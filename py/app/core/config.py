"""Read settings supplied by the supervisor. Validate installation keys at startup."""
import os
import logging
from typing import List, Dict, Optional

from app.config import normalize_environment

logger = logging.getLogger(__name__)


def _get_secret(name: str, default: str = "") -> str:
    """Only operator-selected settings and generated installation secrets are passed through."""
    return os.environ.get(name) or default


class SecurityValidationError(Exception):
    """Raised when security configuration is invalid or missing."""
    pass


class Settings:
    """Application settings with security validation."""

    # Database
    DATABASE_URL: str = os.getenv(
        "DATABASE_URL", ""
    )

    # Security - installation keys supplied by the supervisor
    # Use properties for validated access
    _ENCRYPTION_KEY: Optional[str] = None  # Lazy loaded
    _API_KEY_PEPPER: Optional[str] = None  # Lazy loaded
    _secrets_loaded: bool = False

    @classmethod
    def _load_secrets(cls) -> None:
        """Load the per-installation secrets."""
        if cls._secrets_loaded:
            return
        cls._ENCRYPTION_KEY = _get_secret("ENCRYPTION_KEY") or None
        cls._API_KEY_PEPPER = _get_secret("API_KEY_PEPPER") or None
        cls._secrets_loaded = True

    # Minimum local key lengths
    MIN_ENCRYPTION_KEY_LENGTH: int = 32  # 256 bits
    MIN_API_KEY_PEPPER_LENGTH: int = 32  # 256 bits

    @property
    def ENCRYPTION_KEY(self) -> str:
        """
        Get validated encryption key.

        Raises:
            SecurityValidationError: If key is missing or too short in production
        """
        self._load_secrets()
        key = self._ENCRYPTION_KEY
        env = normalize_environment()

        if not key:
            if env in ("production", "staging"):
                raise SecurityValidationError(
                    "ENCRYPTION_KEY environment variable is REQUIRED in production. "
                    "Generate one with: python3 -c \"import secrets; print(secrets.token_urlsafe(32))\""
                )
            logger.warning(
                "⚠️  ENCRYPTION_KEY not set - using empty key (INSECURE, dev only)"
            )
            return ""

        if len(key) < self.MIN_ENCRYPTION_KEY_LENGTH:
            if env in ("production", "staging"):
                raise SecurityValidationError(
                    f"ENCRYPTION_KEY must be at least {self.MIN_ENCRYPTION_KEY_LENGTH} characters. "
                    f"Current length: {len(key)}"
                )
            logger.warning(
                f"⚠️  ENCRYPTION_KEY is shorter than recommended ({len(key)} < {self.MIN_ENCRYPTION_KEY_LENGTH})"
            )

        return key

    @property
    def API_KEY_PEPPER(self) -> str:
        """
        Get validated API key pepper.

        Raises:
            SecurityValidationError: If pepper is missing or too short in production
        """
        self._load_secrets()
        pepper = self._API_KEY_PEPPER
        env = normalize_environment()

        if not pepper:
            if env in ("production", "staging"):
                raise SecurityValidationError(
                    "API_KEY_PEPPER environment variable is REQUIRED in production. "
                    "Generate one with: python3 -c \"import secrets; print(secrets.token_hex(32))\""
                )
            logger.warning(
                "⚠️  API_KEY_PEPPER not set - API key hashing is INSECURE (dev only)"
            )
            return ""

        if len(pepper) < self.MIN_API_KEY_PEPPER_LENGTH:
            if env in ("production", "staging"):
                raise SecurityValidationError(
                    f"API_KEY_PEPPER must be at least {self.MIN_API_KEY_PEPPER_LENGTH} characters. "
                    f"Current length: {len(pepper)}"
                )
            logger.warning(
                f"⚠️  API_KEY_PEPPER is shorter than recommended ({len(pepper)} < {self.MIN_API_KEY_PEPPER_LENGTH})"
            )

        return pepper

    def validate_security_settings(self) -> bool:
        """
        Validate all security-critical settings at startup.

        Call this during application initialization to catch misconfigurations early.

        Returns:
            True if all validations pass

        Raises:
            SecurityValidationError: If any security setting is invalid
        """
        env = normalize_environment()
        errors: List[str] = []
        warnings: List[str] = []

        # Check ENCRYPTION_KEY
        try:
            _ = self.ENCRYPTION_KEY
        except SecurityValidationError as e:
            errors.append(str(e))

        # Check API_KEY_PEPPER
        try:
            _ = self.API_KEY_PEPPER
        except SecurityValidationError as e:
            errors.append(str(e))

        if len(self.JWT_SIGNING_KEY) < 32:
            errors.append("JWT_SIGNING_KEY must contain at least 32 random characters")

        # Check DATABASE_URL
        if not self.DATABASE_URL:
            if env in ("production", "staging"):
                errors.append("DATABASE_URL is required in production")
            else:
                warnings.append("DATABASE_URL not set")

        # Log warnings
        for warning in warnings:
            logger.warning(f"⚠️  {warning}")

        # Raise if errors in production
        if errors:
            error_msg = "Security validation failed:\n" + "\n".join(f"  - {e}" for e in errors)
            raise SecurityValidationError(error_msg)

        if env in ("production", "staging"):
            logger.info("✅ Security settings validated successfully")

        return True

    # API Key Rate Limiting
    API_KEY_DEFAULT_RATE_LIMIT: int = int(os.getenv("API_KEY_DEFAULT_RATE_LIMIT", "500"))  # Per-key requests/minute (api-key traffic bucket)
    API_KEY_USER_RATE_LIMIT: int = int(os.getenv("API_KEY_USER_RATE_LIMIT", "1000"))  # Total per-user requests/minute — the plan-agnostic "api" throttle
    API_KEY_MAX_PER_USER: int = int(os.getenv("API_KEY_MAX_PER_USER", "10"))  # Max keys per user

    # Redis
    REDIS_URL: str = os.getenv("REDIS_URL", "redis://localhost:6379")

    # OAuth2 hybrid callback: backend redirects user agent here after token exchange.
    # FE landing page reads ?status, ?integration, ?credential_id, ?error_code, ?message.
    OAUTH_FRONTEND_REDIRECT_BASE: str = os.getenv(
        "OAUTH_FRONTEND_REDIRECT_BASE", os.getenv("FRONTEND_URL", "http://localhost:3000")
    )
    OAUTH_FRONTEND_CALLBACK_PATH: str = os.getenv(
        "OAUTH_FRONTEND_CALLBACK_PATH", "/oauth/callback"
    )

    # Operator-managed OAuth clients
    # GitHub OAuth2
    GITHUB_OAUTH2_CLIENT_ID: str = _get_secret("GITHUB_OAUTH2_CLIENT_ID", "")
    GITHUB_OAUTH2_CLIENT_SECRET: str = _get_secret("GITHUB_OAUTH2_CLIENT_SECRET", "")

    # Google OAuth2
    GOOGLE_OAUTH2_CLIENT_ID: str = _get_secret("GOOGLE_OAUTH2_CLIENT_ID", "")
    GOOGLE_OAUTH2_CLIENT_SECRET: str = _get_secret("GOOGLE_OAUTH2_CLIENT_SECRET", "")

    GMAIL_OAUTH2_CLIENT_ID: str = _get_secret("GMAIL_OAUTH2_CLIENT_ID", "")
    GMAIL_OAUTH2_CLIENT_SECRET: str = _get_secret("GMAIL_OAUTH2_CLIENT_SECRET", "")

    GOOGLE_DRIVE_OAUTH2_CLIENT_ID: str = _get_secret("GOOGLE_DRIVE_OAUTH2_CLIENT_ID", "")
    GOOGLE_DRIVE_OAUTH2_CLIENT_SECRET: str = _get_secret("GOOGLE_DRIVE_OAUTH2_CLIENT_SECRET", "")

    # Notion OAuth2
    NOTION_OAUTH2_CLIENT_ID: str = _get_secret("NOTION_OAUTH2_CLIENT_ID", "")
    NOTION_OAUTH2_CLIENT_SECRET: str = _get_secret("NOTION_OAUTH2_CLIENT_SECRET", "")

    # Slack OAuth2
    SLACK_OAUTH2_CLIENT_ID: str = _get_secret("SLACK_OAUTH2_CLIENT_ID", "")
    SLACK_OAUTH2_CLIENT_SECRET: str = _get_secret("SLACK_OAUTH2_CLIENT_SECRET", "")

    # Calendly OAuth2
    CALENDLY_OAUTH2_CLIENT_ID: str = _get_secret("CALENDLY_OAUTH2_CLIENT_ID", "")
    CALENDLY_OAUTH2_CLIENT_SECRET: str = _get_secret("CALENDLY_OAUTH2_CLIENT_SECRET", "")

    # Hubspot OAuth2
    HUBSPOT_OAUTH2_CLIENT_ID: str = _get_secret("HUBSPOT_OAUTH2_CLIENT_ID", "")
    HUBSPOT_OAUTH2_CLIENT_SECRET: str = _get_secret("HUBSPOT_OAUTH2_CLIENT_SECRET", "")

    # Intercom OAuth2
    INTERCOM_OAUTH2_CLIENT_ID: str = _get_secret("INTERCOM_OAUTH2_CLIENT_ID", "")
    INTERCOM_OAUTH2_CLIENT_SECRET: str = _get_secret("INTERCOM_OAUTH2_CLIENT_SECRET", "")

    # Pinterest OAuth2
    PINTEREST_OAUTH2_CLIENT_ID: str = _get_secret("PINTEREST_OAUTH2_CLIENT_ID", "")
    PINTEREST_OAUTH2_CLIENT_SECRET: str = _get_secret("PINTEREST_OAUTH2_CLIENT_SECRET", "")

    # Legacy OAuth settings (kept for backward compatibility - can be removed later)
    REDDIT_CLIENT_ID: str = _get_secret("REDDIT_CLIENT_ID", "")
    REDDIT_CLIENT_SECRET: str = _get_secret("REDDIT_CLIENT_SECRET", "")

    # Server
    BASE_URL: str = os.getenv("BASE_URL", "http://localhost:8000")
    ENVIRONMENT: str = normalize_environment()
    DEBUG: bool = os.getenv("DEBUG", "false").lower() == "true"
    FRONTEND_URL: str = os.getenv("FRONTEND_URL", "http://localhost:3000")

    JWT_SIGNING_KEY: str = os.getenv("JWT_SIGNING_KEY", "")
    SETUP_TOKEN: str = os.getenv("SETUP_TOKEN", "")

    # Inbound MCP OAuth is enabled only after a vetted authorization server is
    # configured. Server-scoped static keys remain independently available.
    MCP_OAUTH_ENABLED: bool = os.getenv("MCP_OAUTH_ENABLED", "false").lower() == "true"
    # Public base URL of the universal MCP gateway host (e.g.
    # https://connect.modulex.example). Distinct from BASE_URL: the gateway is the
    # OAuth resource tokens are audience-bound to, so it must be stable.
    MCP_GATEWAY_BASE_URL: str = os.getenv("MCP_GATEWAY_BASE_URL", "")
    # Apex under which each Project's default subdomain is minted, e.g.
    # "modulex.example" -> https://{subdomain_label}.modulex.example. Like
    # MCP_GATEWAY_BASE_URL this must be STABLE: customers hand the resulting
    # host to their own end-users, so changing it breaks every live project URL.
    # Empty disables default-subdomain URL construction (project hosts are then
    # custom-domain only).
    PROJECTS_BASE_DOMAIN: str = os.getenv("PROJECTS_BASE_DOMAIN", "")
    # What a customer points their own hostname at, and the ownership token they
    # must publish, when binding a custom domain. Both are environment facts the
    # backend must hand to the UI: the CNAME target is the ingress FQDN, and the
    # TXT value is the Container App's customDomainVerificationId. Empty means
    # custom domains are not offered in this environment.
    PROJECTS_CUSTOM_DOMAIN_CNAME_TARGET: str = os.getenv(
        "PROJECTS_CUSTOM_DOMAIN_CNAME_TARGET", ""
    )
    PROJECTS_CUSTOM_DOMAIN_VERIFICATION_ID: str = os.getenv(
        "PROJECTS_CUSTOM_DOMAIN_VERIFICATION_ID", ""
    )
    MCP_ALL_DEPLOYED_SCOPE_ENABLED: bool = (
        os.getenv("MCP_ALL_DEPLOYED_SCOPE_ENABLED", "false").lower() == "true"
    )
    MCP_OAUTH_ISSUER: str = _get_secret("MCP_OAUTH_ISSUER", "")

    # Separate HMAC key for short-lived file upload authorizations.
    INTERNAL_API_SECRET: str = _get_secret("INTERNAL_API_SECRET", "")

    # CORS - comma-separated origins (e.g. "https://app.x.com,https://www.x.com").
    # Fails CLOSED: an unset/blank value yields NO cross-origin allowance in prod/staging (CI sets
    # the real origins) instead of the old "*", which — combined with allow_credentials=True —
    # echoes any origin the moment a cookie appears on the API. Dev keeps
    # localhost defaults so the local FE / Tauri shell work without extra config.
    ALLOWED_HOSTS: List[str] = (
        [h.strip() for h in os.getenv("ALLOWED_HOSTS", "").split(",") if h.strip()]
        or ([] if normalize_environment() in ("production", "staging")
            else ["http://localhost:3000", "http://localhost:1420", "http://127.0.0.1:3000"])
    )
    # Browser-origin allowlist for the public MCP transport. Non-browser MCP
    # clients normally omit Origin; an empty deployed allowlist rejects every
    # supplied Origin and protects the endpoint from DNS-rebinding attacks.
    MCP_ALLOWED_ORIGINS: List[str] = (
        [h.strip() for h in os.getenv("MCP_ALLOWED_ORIGINS", "").split(",") if h.strip()]
        or ([] if normalize_environment() in ("production", "staging")
            else ["http://localhost:3000", "http://127.0.0.1:3000"])
    )

    # Logging
    LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO")
    # System health-check endpoint API key (read-only diagnostics at
    # /system/health/oauth). Empty value disables the endpoint with 503.
    HEALTH_CHECK_API_KEY: str = _get_secret("HEALTH_CHECK_API_KEY", "")

    # Log retention policies (in days)
    LOG_RETENTION_POLICIES: Dict[str, int] = {
        "audit_logs_days": 365,  # Unified audit log retention
    }

settings = Settings()
