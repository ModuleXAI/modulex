"""
Model Resolution Service

Resolves standardized model IDs to actual provider-specific model names
using the integration catalog. This allows us to use friendly model names
in our internal systems while ensuring proper API calls to LLM providers.

Author: ModuleX Team
Date: 2025-01-24
"""

import json
import logging
from pathlib import Path
from typing import Dict, Any, Optional

logger = logging.getLogger(__name__)


class ModelResolutionService:
    """
    Service for resolving model names from integration catalog.

    This service maps standardized model IDs (like 'claude-haiku-3.5')
    to actual provider model names (like 'claude-3-5-haiku-20241022').
    """

    def __init__(self):
        """Initialize the model resolution service."""
        self._integration_catalog: Dict[str, Any] = {}
        self._model_cache: Dict[str, str] = {}
        self._load_integration_catalog()

    def _load_integration_catalog(self) -> None:
        """Load integration catalog from JSON files."""
        try:
            # Path to integrations directory
            integrations_path = Path(__file__).parent.parent / "integrations" / "llm_providers"

            if not integrations_path.exists():
                logger.warning("Integration catalog directory not found: %s", integrations_path)
                return

            from app.services.local_model import catalog_entry
            local = catalog_entry()
            if local:
                self._integration_catalog[local["name"]] = local
            # Load all LLM provider integration files
            for integration_file in integrations_path.glob("*.json"):
                try:
                    with open(integration_file, 'r') as f:
                        integration_data = json.load(f)

                    # Only process LLM provider integrations
                    if integration_data.get("integration_type") == "llm_provider":
                        integration_name = integration_data.get("name")
                        if integration_name:
                            self._integration_catalog[integration_name] = integration_data
                            logger.info(
                                "[model_resolution] Loaded integration: %s with %d models",
                                integration_name,
                                len(integration_data.get("models", []))
                            )

                            # Cache model mappings for this integration
                            for model in integration_data.get("models", []):
                                model_id = model.get("id")
                                if model_id:
                                    # Check if model has body_extra with model name
                                    body_extra = model.get("body_extra", {})
                                    actual_model_name = body_extra.get("model")

                                    if actual_model_name:
                                        # Map standardized ID to actual model name
                                        cache_key = f"{integration_name}:{model_id}"
                                        self._model_cache[cache_key] = actual_model_name
                                        logger.debug(
                                            "[model_resolution] Cached model mapping: %s -> %s",
                                            cache_key,
                                            actual_model_name
                                        )

                except Exception as e:
                    logger.error(
                        "[model_resolution] Failed to load integration file %s: %s",
                        integration_file,
                        str(e)
                    )

            logger.info(
                "[model_resolution] Integration catalog loaded: %d integrations, %d model mappings cached",
                len(self._integration_catalog),
                len(self._model_cache)
            )

        except Exception as e:
            logger.error(
                "[model_resolution] Failed to load integration catalog: %s",
                str(e)
            )

    def resolve_model_name(
        self,
        integration_name: str,
        model_id: str,
        provider_id: Optional[str] = None
    ) -> str:
        """
        Resolve standardized model ID to actual provider model name.

        Args:
            integration_name: Integration name (e.g., 'anthropic', 'openai')
            model_id: Standardized model ID (e.g., 'claude-haiku-3.5')
            provider_id: Optional provider ID for verification

        Returns:
            Actual model name to use with LLM provider API

        Raises:
            ValueError: If integration or model not found
        """
        # Try to get from cache first
        cache_key = f"{integration_name}:{model_id}"
        if cache_key in self._model_cache:
            actual_model_name = self._model_cache[cache_key]
            logger.debug(
                "[model_resolution] Resolved model from cache: %s -> %s",
                cache_key,
                actual_model_name
            )
            return actual_model_name

        # Resolve to the model that will ACTUALLY serve: follows deprecation/maintenance
        # routing (replacement_id), and falls back to the integration default for unknown
        # ids — so we never send a bogus slug that 400s at the provider.
        model = self._effective_model(integration_name, model_id)
        if model is None:
            logger.warning(
                "[model_resolution] %s/%s unresolved and no default; using model_id as-is",
                integration_name, model_id
            )
            return model_id

        actual_model_name = (model.get("body_extra") or {}).get("model") or model.get("id")
        self._model_cache[cache_key] = actual_model_name
        logger.info(
            "[model_resolution] Resolved model: %s -> %s", cache_key, actual_model_name
        )
        return actual_model_name

    def get_model_config(
        self,
        integration_name: str,
        model_id: str
    ) -> Optional[Dict[str, Any]]:
        """
        Get full model configuration from integration catalog.

        Args:
            integration_name: Integration name
            model_id: Standardized model ID

        Returns:
            Model configuration dict or None if not found
        """
        # Returns the EFFECTIVE model config (follows deprecation/maintenance routing) so
        # callers reading body_extra/provider routing get the serving model's settings.
        return self._effective_model(integration_name, model_id)

    def list_available_models(self, integration_name: str) -> list:
        """
        List all available models for an integration.

        Args:
            integration_name: Integration name

        Returns:
            List of model IDs for the integration
        """
        integration = self._integration_catalog.get(integration_name)
        if not integration:
            return []

        models = integration.get("models", [])
        return [model.get("id") for model in models if model.get("id")]

    def get_integration_info(self, integration_name: str) -> Optional[Dict[str, Any]]:
        """
        Get integration information from catalog.

        Args:
            integration_name: Integration name

        Returns:
            Integration configuration dict or None if not found
        """
        return self._integration_catalog.get(integration_name)

    def get_default_composer_llm(
        self, integration_name: str
    ) -> Optional[Dict[str, str]]:
        """Build the default ``composer_llm`` selection for an integration.

        Picks the first SERVING model — _default_model skips deprecated/maintenance
        models and any carrying a replacement_id — and shapes it as a ready-to-store
        composer_llm dict: ``{integration_name, provider_id, model_id}``.

        This honours the catalog-author ordering convention ("first = recommended")
        from the in-memory catalog (no JSON re-read), so the pick tracks catalog
        refreshes without code changes and can NEVER select a deprecated model.
        Returns None if the integration has no serving model (e.g. catalog not
        loaded), letting callers decide their own last-resort fallback.
        """
        model = self._default_model(integration_name)
        if not model:
            return None
        model_id = model.get("id")
        provider_id = model.get("provider_id")
        if not model_id or not provider_id:
            return None
        return {
            "integration_name": integration_name,
            "provider_id": provider_id,
            "model_id": model_id,
        }

    # --- Deprecation / maintenance routing -------------------------------------------
    # A model whose status is one of these no longer serves under its own id; requests
    # are routed to its `replacement_id`.
    _ROUTED_STATUSES = ("deprecated", "maintenance")
    def _find_model(self, integration_name: str, model_id: str) -> Optional[Dict[str, Any]]:
        integration = self._integration_catalog.get(integration_name)
        if not integration:
            return None
        for model in integration.get("models", []):
            if model.get("id") == model_id:
                return model
        return None

    def _default_model(self, integration_name: str) -> Optional[Dict[str, Any]]:
        """First model that can actually serve (healthy, no replacement) — the safety-net
        fallback when a requested model_id is unknown or has no valid replacement."""
        integration = self._integration_catalog.get(integration_name)
        if not integration:
            return None
        for model in integration.get("models", []):
            status = model.get("status", "healthy")
            if status not in self._ROUTED_STATUSES and not model.get("replacement_id"):
                return model
        return None

    def _effective_model(self, integration_name: str, model_id: str) -> Optional[Dict[str, Any]]:
        """Resolve a model_id to the model that should ACTUALLY serve it.

        Follows `replacement_id` for deprecated/maintenance models (cycle- and depth-
        guarded). If the model (or chain) can't resolve, falls back to the integration's
        default model. Returns None only if there is no default either.
        """
        seen: set = set()
        current = model_id
        for _ in range(8):  # depth guard
            if current in seen:
                logger.warning(
                    "[model_resolution] replacement cycle at %s/%s", integration_name, current
                )
                break
            seen.add(current)
            model = self._find_model(integration_name, current)
            if model is None:
                break
            if model.get("status", "healthy") in self._ROUTED_STATUSES:
                repl = model.get("replacement_id")
                if repl:
                    current = repl
                    continue
                break  # routed status but no replacement -> default
            return model  # healthy / serving model

        # Preserve custom model IDs and provider slugs.
        return None

    def resolve_effective_model_id(self, integration_name: str, model_id: str) -> str:
        """The model_id that will actually serve (after deprecation routing / fallback).

        Used so usage/pricing/attribution record the SERVED model, not the requested one.
        Returns the original model_id if nothing resolves (last-resort, lets the provider
        error visibly rather than silently mis-billing).
        """
        model = self._effective_model(integration_name, model_id)
        return model.get("id") if model else model_id


# Global instance
_model_resolution_service = None


def get_model_resolution_service() -> ModelResolutionService:
    """
    Get the global model resolution service instance.

    Returns:
        ModelResolutionService instance
    """
    global _model_resolution_service
    if _model_resolution_service is None:
        _model_resolution_service = ModelResolutionService()
    return _model_resolution_service


def resolve_model_name(
    integration_name: str,
    model_id: str,
    provider_id: Optional[str] = None
) -> str:
    """
    Convenience function to resolve model name.

    Args:
        integration_name: Integration name (e.g., 'anthropic', 'openai')
        model_id: Standardized model ID (e.g., 'claude-haiku-3.5')
        provider_id: Optional provider ID for verification

    Returns:
        Actual model name to use with LLM provider API
    """
    service = get_model_resolution_service()
    return service.resolve_model_name(integration_name, model_id, provider_id)