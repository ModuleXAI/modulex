"""Direct integration-tool execution for the composer/assistant agents.

ONE generic meta-tool — `execute_integration_tool(integration, tool, params)` —
that runs a single integration action with the organization's credentials,
reusing the workflow tool-execution seam (create_tools_from_db_list ->
ToolExecutor: credential resolve -> decrypt -> OAuth refresh -> execute ->
usage logging). It is registered on BOTH the assistant and composer profiles.

Three safety properties:
  1. APPROVAL GATE (enforced, not prompt-suggested): write/destructive/unknown
     actions pause via interrupt() for an explicit user yes/no BEFORE executing.
     Read-shaped actions in the frozen allowlist run immediately. See
     tool_exec_gating.requires_approval.
  2. NO CREDENTIAL EXPOSURE: the agent never sees or chooses credentials — the
     seam resolves the org's default credential for the integration internally.
     Missing credential -> structured `needs_credential` so the agent can fire
     request_credential and retry.
  3. OUTPUT TRUNCATION: tool output is capped before it re-enters the agent loop
     (a list_* call can return hundreds of KB).
"""
from __future__ import annotations

import json
import logging
import uuid
from typing import Any, Callable, Dict, List, Optional

from langgraph.types import interrupt

from app.models.composer_events import (
    ComposerUserInputRequestEvent,
    YesNoRequest,
)
from .tool_exec_gating import requires_approval

logger = logging.getLogger(__name__)

# Cap on the JSON size of a tool result fed back into the agent loop.
_MAX_RESULT_CHARS = 8000

# Param keys whose VALUES are masked in the approval-card preview (so a secret an
# LLM put into params doesn't get echoed into the SSE/audit trail).
_SECRET_KEY_HINTS = (
    "key", "token", "secret", "password", "passwd", "authorization",
    "auth", "credential", "bearer", "api_key", "access_token",
)


def _redact_params_preview(params: Dict[str, Any]) -> Dict[str, Any]:
    """Shallow-redact secret-looking keys for the approval-card preview only."""
    out: Dict[str, Any] = {}
    for k, v in params.items():
        if any(hint in k.lower() for hint in _SECRET_KEY_HINTS):
            out[k] = "***"
        else:
            out[k] = v
    return out


def _truncate_result(result: Any) -> Any:
    """Bound the size of a tool result before it re-enters the agent context."""
    try:
        as_text = result if isinstance(result, str) else json.dumps(result, default=str)
    except Exception:
        as_text = str(result)
    if len(as_text) <= _MAX_RESULT_CHARS:
        return result
    return {
        "_truncated": True,
        "_original_chars": len(as_text),
        "preview": as_text[:_MAX_RESULT_CHARS],
        "note": (
            "Output truncated. Narrow the request (filters, pagination, a smaller "
            "page size) if you need the rest."
        ),
    }


def _accepted_argument_names(tool: Any) -> Optional[set]:
    """Parameter names an action accepts, or None when the schema is unreadable.

    None and an empty set are deliberately different: "we could not look" must
    not be treated as "the action accepts nothing", which would refuse every
    pinned call for a tool whose schema we simply failed to read.
    """
    try:
        args = getattr(tool, "args", None)
        if isinstance(args, dict) and args:
            return set(args)
    except Exception:  # pragma: no cover - a property that raises is still "unreadable"
        pass
    fields = getattr(getattr(tool, "args_schema", None), "model_fields", None)
    if isinstance(fields, dict) and fields:
        return set(fields)
    return None


def create_execution_tools(
    organization_id: str,
    user_id: str,
    db_session_maker: Any,
    composer_chat_id: Optional[str] = None,
    profile: str = "composer",
    allowed_integrations: Optional[frozenset] = None,
    credential_ids: Optional[Dict[str, str]] = None,
    hitl_enabled: bool = True,
    pinned_arguments: Optional[Dict[str, Dict[str, Any]]] = None,
) -> List[Callable]:
    """Build the direct-execution tool(s) bound to this org/user context.

    `profile` selects the approval policy (see tool_exec_gating.requires_approval):
    assistant gates only catastrophic actions; composer default-denies.

    The last three arguments exist for surfaces with no human in the loop
    (Project assistant endpoints, served to the organization's external
    end-users). Defaults preserve the composer/assistant behaviour exactly:

    * `allowed_integrations` — when set, an integration outside the set is
      refused before anything else. Deny-by-default capability scoping; without
      it an external end-user would reach every integration the organization has.
    * `credential_ids` — pins which credential each integration resolves to,
      instead of letting resolution pick the org default (or, when no default
      exists, ANY valid org credential for that integration).
    * `hitl_enabled` — when False, an action that would pause for approval is
      REFUSED instead. There is no one to approve on an unattended endpoint, and
      raising interrupt() there would hang the request until a 7-day sentinel
      expired.
    * `pinned_arguments` — `{integration_name: {arg: value}}` the model can
      neither set nor override. This is how a Project endpoint scopes a call to
      the end-user who made it: the organization's credential reaches the whole
      dataset, and "delete my appointment" and "delete every appointment" are
      otherwise the same call with arguments chosen from a stranger's sentence.
      Values must arrive already resolved — this module stays ignorant of
      Projects. NOTE it pins ARGUMENTS, not queries: an action that takes a raw
      filter or SQL string can still reach past the pin, which is why those
      remain on the always-gate list.
    """

    async def execute_integration_tool(
        integration_name: str,
        tool_name: str,
        parameters: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Execute ONE integration action with the org's credentials. Discover the
        exact `tool_name` + `parameters` first via get_integration_details, then call.

        - Read-shaped actions run immediately.
        - Write/destructive actions auto-PAUSE for user approval (do NOT ask separately).
        - `status=="needs_credential"` -> call request_credential, then retry.
        - NEVER put credentials/tokens in `parameters` (injected automatically).

        Returns a dict with `status` in
        {ok, cancelled, needs_credential, error}.
        """
        params = parameters or {}

        # --- 0. Capability allowlist --------------------------------------
        # Deny-by-default for unattended surfaces. Checked before the approval
        # gate so a disallowed integration can never even surface a prompt.
        if allowed_integrations is not None and integration_name not in allowed_integrations:
            logger.info(
                "[execute_integration_tool] integration not allowed on this surface: %s",
                integration_name,
            )
            return {
                "status": "error",
                "integration_name": integration_name,
                "tool_name": tool_name,
                "error": (
                    f"The integration '{integration_name}' is not available on this "
                    "endpoint."
                ),
            }

        # --- 0.5 Pinned arguments -----------------------------------------
        # Applied BEFORE the approval gate so an approval preview shows the
        # arguments that will actually run, and so the model cannot smuggle a
        # different scope past a human who only skims the prompt.
        pinned = (pinned_arguments or {}).get(integration_name) or {}
        if pinned:
            contested = sorted(
                key for key, value in pinned.items()
                if key in params and params[key] != value
            )
            if contested:
                # The model supplied its own value for a scoping argument. The
                # pin wins; this is logged because a model repeatedly trying to
                # widen its own scope is worth seeing. Names only, never values.
                logger.warning(
                    "[execute_integration_tool] pinned arguments overrode model-supplied "
                    "values on %s.%s: %s",
                    integration_name, tool_name, contested,
                )
            params = {**params, **pinned}

        # --- 1. Enforced approval gate ------------------------------------
        if requires_approval(integration_name, tool_name, profile=profile):
            if not hitl_enabled:
                # Fail closed: no human can answer on this surface, so a
                # destructive action is refused rather than silently executed.
                logger.info(
                    "[execute_integration_tool] approval required but HITL is "
                    "disabled on this surface: %s.%s",
                    integration_name, tool_name,
                )
                return {
                    "status": "blocked",
                    "integration_name": integration_name,
                    "tool_name": tool_name,
                    "reason": (
                        "This action requires human approval and cannot run on "
                        "this endpoint."
                    ),
                }
            request_id = f"exec-{uuid.uuid4().hex[:12]}"
            payload = YesNoRequest(
                request_id=request_id,
                message=(
                    f"Run **{integration_name}.{tool_name}** with your "
                    f"organization's credentials? This performs a real action"
                    + (f" with:\n```json\n{json.dumps(_redact_params_preview(params), indent=2, default=str)[:600]}\n```" if params else ".")
                ),
                yes_label="Run it",
                no_label="Cancel",
                required=False,  # Skip == do not run (safe default)
                context={
                    "action": "execute_integration_tool",
                    "integration_name": integration_name,
                    "tool_name": tool_name,
                },
            )
            envelope = ComposerUserInputRequestEvent(data=payload)
            logger.info(
                "[execute_integration_tool] approval interrupt: %s.%s request_id=%s",
                integration_name, tool_name, request_id,
            )
            response = interrupt(envelope.model_dump())
            approved = (
                isinstance(response, dict)
                and response.get("kind") == "yes_no"
                and response.get("answer") is True
            )
            if not approved:
                return {
                    "status": "cancelled",
                    "integration_name": integration_name,
                    "tool_name": tool_name,
                    "reason": "User did not approve the action.",
                }

        # --- 2. Resolve + execute via the workflow tool seam --------------
        # Imported lazily: app.tools pulls in heavy integration machinery.
        from app.tools import create_tools_from_db_list
        from app.services.credential_resolution_service import NoCredentialFoundError

        try:
            async with db_session_maker() as db:
                tool_definition: Dict[str, Any] = {
                    "integration_name": integration_name,
                    "service_name": tool_name,
                }
                # Pin the allowlisted credential rather than letting resolution
                # fall back to the org default — or, when there is no default, to
                # ANY valid org credential for the integration.
                pinned_credential = (credential_ids or {}).get(integration_name)
                if pinned_credential:
                    tool_definition["credential_id"] = pinned_credential
                tools = await create_tools_from_db_list(
                    db,
                    organization_id,
                    user_id,
                    [tool_definition],
                    composer_chat_id=composer_chat_id,  # per-chat usage attribution
                )
                if not tools:
                    return {
                        "status": "error",
                        "error": (
                            f"No action '{tool_name}' found for integration "
                            f"'{integration_name}'. Use get_integration_details "
                            f"to list valid actions."
                        ),
                    }

                # A pinned argument the action does not accept is INERT: the call
                # runs UNSCOPED while looking configured. Same failure as an
                # unresolved placeholder, one layer up — and invisible to the
                # admin, because the argument name is free text with no spell
                # check. Refuse rather than run wide.
                if pinned:
                    accepted = _accepted_argument_names(tools[0])
                    unknown = sorted(set(pinned) - accepted) if accepted else []
                    if unknown:
                        logger.warning(
                            "[execute_integration_tool] refusing %s.%s: pinned arguments "
                            "%s are not accepted by the action",
                            integration_name, tool_name, unknown,
                        )
                        return {
                            "status": "error",
                            "integration_name": integration_name,
                            "tool_name": tool_name,
                            "error": (
                                f"This endpoint pins {unknown} for '{integration_name}', "
                                f"but '{tool_name}' does not accept "
                                f"{'those arguments' if len(unknown) > 1 else 'that argument'}. "
                                "Refusing, because an argument the action ignores would leave "
                                "the call unscoped."
                            ),
                        }
                    if accepted is None:
                        # Our catalog's gap, not the admin's — so this is logged
                        # for operators rather than turned into a refusal that
                        # nobody on their side could act on.
                        logger.warning(
                            "[execute_integration_tool] no readable parameter schema for "
                            "%s.%s; pinned arguments applied without verification",
                            integration_name, tool_name,
                        )

                raw = await tools[0].ainvoke(params)
        except NoCredentialFoundError as exc:
            logger.info(
                "[execute_integration_tool] no credential for %s: %s",
                integration_name, exc,
            )
            return {
                "status": "needs_credential",
                "integration_name": integration_name,
                "tool_name": tool_name,
                "message": (
                    f"The organization has no credential for '{integration_name}'. "
                    f"Call request_credential for it, then retry."
                ),
            }
        except Exception as exc:  # pragma: no cover — surface as a tool error the LLM can react to
            logger.warning(
                "[execute_integration_tool] %s.%s failed: %s",
                integration_name, tool_name, exc,
            )
            return {
                "status": "error",
                "integration_name": integration_name,
                "tool_name": tool_name,
                "error": str(exc)[:500],
            }

        # ok path drops the integration_name/tool_name echo — the model already knows
        # which call it made (it's in the preceding tool_call). The error/cancelled/
        # needs_credential branches KEEP them (they aid self-correction).
        return {"status": "ok", "result": _truncate_result(raw)}

    return [execute_integration_tool]
