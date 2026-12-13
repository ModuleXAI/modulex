"""
LLM max_tokens resolver.

Reads `py/app/config/llm_max_tokens.json` once at import time and resolves
the max output tokens to apply per (scenario, integration, model) tuple.

Resolution order:
    1. models["{integration_name}:{model_id}"][scenario]
    2. defaults[scenario]
    3. None  (caller forwards None -> provider default)

Backend-only: this file is never exposed via any API response.
"""
import json
import logging
from pathlib import Path
from threading import Lock
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

_CONFIG_PATH = (
    Path(__file__).parent.parent / "config" / "llm_max_tokens.json"
)

SCENARIOS = (
    "simple_chat",
    "chat_with_knowledge",
    "workflow_llm_node",
    "workflow_agent_node",
    "composer_main",
    "composer_subagent",
)

_config: Optional[Dict[str, Any]] = None
_load_lock = Lock()


def _load_config() -> Dict[str, Any]:
    global _config
    if _config is not None:
        return _config
    with _load_lock:
        if _config is not None:
            return _config
        try:
            with open(_CONFIG_PATH, "r") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError("llm_max_tokens.json root must be an object")
            _config = {
                "defaults": data.get("defaults") or {},
                "models": data.get("models") or {},
            }
            logger.info(
                "[llm_max_tokens] Loaded config from %s (defaults=%d, model_overrides=%d)",
                _CONFIG_PATH,
                len(_config["defaults"]),
                len(_config["models"]),
            )
        except FileNotFoundError:
            logger.warning(
                "[llm_max_tokens] Config file not found at %s — all scenarios will use provider defaults",
                _CONFIG_PATH,
            )
            _config = {"defaults": {}, "models": {}}
        except Exception as e:
            logger.error(
                "[llm_max_tokens] Failed to load %s: %s — falling back to provider defaults",
                _CONFIG_PATH,
                e,
            )
            _config = {"defaults": {}, "models": {}}
        return _config


def resolve_max_tokens(
    scenario: str,
    integration_name: str,
    model_id: str,
) -> Optional[int]:
    """Return max_tokens to send to the LLM, or None to use provider default.

    Args:
        scenario: one of SCENARIOS
        integration_name: LLMConfig.integration_name (e.g. "anthropic", "openai")
        model_id: LLMConfig.model_id (catalog ID, e.g. "claude-opus-4.6")
    """
    if scenario not in SCENARIOS:
        logger.warning(
            "[llm_max_tokens] Unknown scenario '%s' — using provider default",
            scenario,
        )
        return None

    cfg = _load_config()
    key = f"{integration_name}:{model_id}"

    model_overrides = cfg["models"].get(key)
    if isinstance(model_overrides, dict):
        value = model_overrides.get(scenario)
        if isinstance(value, int) and value > 0:
            return value

    default_value = cfg["defaults"].get(scenario)
    if isinstance(default_value, int) and default_value > 0:
        return default_value

    return None
