"""Discover modulex-integrations package integrations via entry points
and convert their pydantic manifest + @tool tuple into the same dict
shape produced by legacy ``*_integration.json`` files.

Both auto_loader and integration_catalog_service consult this module
first; an unmatched name falls back to the legacy JSON path.
"""
from __future__ import annotations

import json
import logging
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any, get_type_hints

logger = logging.getLogger(__name__)

_ENTRY_POINT_GROUP = "modulex.tools"
_cache: dict[str, dict[str, Any]] | None = None


def _legacy_action_dict(action: Any, tool: Any | None) -> dict[str, Any]:
    """Convert a pydantic ActionDefinition + matching @tool function
    to the legacy JSON action shape, including a derived output_schema."""
    params: dict[str, Any] = {}
    for pname, pdef in (action.parameters or {}).items():
        entry: dict[str, Any] = {
            "type": pdef.type,
            "description": pdef.description,
        }
        if pdef.required:
            entry["required"] = True
        if pdef.default is not None:
            entry["default"] = pdef.default
        params[pname] = entry

    output_schema: dict[str, Any] = {}
    if tool is not None:
        func = getattr(tool, "coroutine", None) or getattr(tool, "func", None)
        if func is not None:
            try:
                # Resolve stringified annotations (PEP 563 /
                # `from __future__ import annotations`) into real types.
                hints = get_type_hints(func)
            except Exception as exc:  # pragma: no cover — defensive
                logger.warning(
                    "Could not resolve type hints for action %s: %s",
                    action.name, exc,
                )
                hints = getattr(func, "__annotations__", {})
            return_type = hints.get("return")
            if return_type is not None and hasattr(return_type, "model_json_schema"):
                try:
                    output_schema = return_type.model_json_schema()
                except Exception as exc:  # pragma: no cover — defensive
                    logger.warning(
                        "Could not derive JSONSchema for action %s: %s",
                        action.name, exc,
                    )

    return {
        "name": action.name,
        "description": action.description,
        "parameters": params,
        "output_schema": output_schema,
    }


def _legacy_auth_dict(auth: Any) -> dict[str, Any]:
    """Convert a pydantic AuthSchema variant to the legacy JSON shape.

    ``test_endpoint`` may legitimately be ``None`` for integrations that
    front a public API (e.g. instacart) — the schema treats it as
    optional. Emit the key only when a value is present, mirroring how
    legacy JSON manifests for those integrations omitted the field.
    """
    out: dict[str, Any] = {
        "auth_type": auth.auth_type,
        "display_name": auth.display_name,
        "description": auth.description,
        "setup_environment_variables": [
            env.model_dump(exclude_none=True)
            for env in (auth.setup_environment_variables or [])
        ],
    }
    if auth.test_endpoint is not None:
        out["test_endpoint"] = auth.test_endpoint.model_dump(exclude_none=True)
    if auth.setup_instructions:
        from app.core.config import settings
        callback = settings.BASE_URL.rstrip("/") + "/credentials/oauth2/callback"
        out["setup_instructions"] = [
            step.replace("{callback_uri}", callback) for step in auth.setup_instructions
        ]
    # OAuth2-specific extra
    oauth_config = getattr(auth, "oauth_config", None)
    if oauth_config is not None:
        out["oauth_config"] = oauth_config.model_dump(exclude_none=True)
    return out


def _manifest_to_legacy_dict(name: str, mod: Any) -> dict[str, Any]:
    """Turn a loaded modulex_integrations.tools.<name> module into the
    legacy JSON-shaped dict."""
    manifest = mod.manifest
    tools_by_name = {t.name: t for t in (getattr(mod, "TOOLS", ()) or ())}

    return {
        "integration_type": manifest.integration_type,
        "name": manifest.name,
        "display_name": manifest.display_name,
        "description": manifest.description,
        "version": manifest.version,
        "author": manifest.author,
        "logo": manifest.logo,
        "app_url": manifest.app_url,
        "categories": list(manifest.categories or []),
        "actions": [
            _legacy_action_dict(a, tools_by_name.get(a.name))
            for a in (manifest.actions or [])
        ],
        "auth_schemas": [
            _legacy_auth_dict(auth) for auth in (manifest.auth_schemas or [])
        ],
    }


def discover_package_integrations() -> dict[str, dict[str, Any]]:
    """Return ``{integration_name: legacy_shaped_dict}`` for every
    integration discovered via the ``modulex.tools`` entry-point group.

    Result is cached for the process lifetime; restart the worker to pick
    up a freshly-installed package version.
    """
    global _cache
    if _cache is not None:
        return _cache

    discovered: dict[str, dict[str, Any]] = {}
    try:
        eps = list(entry_points(group=_ENTRY_POINT_GROUP))
    except Exception as exc:  # pragma: no cover — defensive
        logger.warning("Failed to query entry points for %s: %s", _ENTRY_POINT_GROUP, exc)
        eps = []

    for ep in eps:
        try:
            mod = ep.load()
            discovered[ep.name] = _manifest_to_legacy_dict(ep.name, mod)
            logger.info("Discovered package integration via entry point: %s -> %s", ep.name, ep.value)
        except Exception as exc:
            logger.error("Could not load entry point %s (%s): %s", ep.name, ep.value, exc)

    _cache = discovered
    return discovered


def load_all_tool_schemas(
    legacy_tools_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Return every tool integration schema available to this process.

    Package-provided integrations (via the ``modulex.tools`` entry-point
    group) take precedence on name collision; ``legacy_tools_path`` —
    when given — is scanned for ``*_integration.json`` files to cover
    integrations that have not yet migrated to a package distribution
    (e.g. ``mcp_server``). Pass ``None`` to load package integrations
    only.

    Single source of truth for catalog sync, OAuth provider sync, and
    any other startup task that needs the full tool integration list.
    """
    schemas: list[dict[str, Any]] = []
    consumed: set[str] = set()

    for name, schema in discover_package_integrations().items():
        entry = dict(schema)
        entry["integration_type"] = "tool"
        schemas.append(entry)
        consumed.add(name)

    if legacy_tools_path is not None and legacy_tools_path.exists():
        for json_file in legacy_tools_path.glob("*_integration.json"):
            name = json_file.stem.replace("_integration", "")
            if name in consumed:
                continue
            try:
                with open(json_file, encoding="utf-8") as fh:
                    entry = json.load(fh)
            except Exception as exc:
                logger.warning("Failed to load %s: %s", json_file.name, exc)
                continue
            entry["integration_type"] = "tool"
            schemas.append(entry)

    return schemas


def get_package_tool_module(integration_name: str) -> str | None:
    """Return the dotted Python path to the @tool module if a package
    provides this integration (e.g. ``modulex_integrations.tools.github.tools``).
    Returns ``None`` if there's no entry point for this name."""
    try:
        for ep in entry_points(group=_ENTRY_POINT_GROUP):
            if ep.name == integration_name:
                return f"{ep.value}.tools"
    except Exception as exc:  # pragma: no cover — defensive
        logger.warning("Failed to query entry points: %s", exc)
    return None


def reset_cache() -> None:
    """Drop the discovery cache (test/diagnostic only)."""
    global _cache
    _cache = None
