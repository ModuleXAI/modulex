"""Composer production HITL tools (Phase 1).

Production-grade tools that pause the composer agent via LangGraph's
`interrupt()` to ask the user a structured question. Supersedes the
Phase 0 single-tool dev fixture.

Each tool:
- Generates a per-tool prefixed `request_id` for audit-row debugging
  (`choice-`, `yesno-`, `text-`, `multi-`). The prefix lets you
  identify the request kind at a glance without joining to
  `composer_interrupt_audit`.
- Builds a typed `*Request` model from `app.models.composer_events`,
  wraps it in `ComposerUserInputRequestEvent`, and calls
  `interrupt(...)` so the graph pauses. The executor's
  `__interrupt__` chunk handler turns this into the SSE
  `user_input_request` event the FE consumes.
- On resume, returns `{"received": <UserInputResponse dict>}`. The
  resume value is whatever the FE submitted via
  `POST /composer/chat/{cid}/resume`; the agent decides what to do
  with it next.

Refs MODULEX_COMPOSER_INTERRUPT_PHASE1_PLAN.md PR 1.

Library grounding (`langgraph-human-in-the-loop` skill):
  - `from langgraph.types import interrupt` — pauses the graph; the
    interrupt payload must be JSON-serializable (hence
    `envelope.model_dump()`).
  - On resume, the tool's node re-runs from the top of the function;
    `interrupt()` returns the value passed via `Command(resume=...)`.
    The `uuid.uuid4()` regeneration on re-run is never observed
    externally (the interrupt point has already been consumed), so
    the tool stays idempotent.
"""
from __future__ import annotations

import logging
import uuid

from langgraph.types import interrupt

from app.models.composer_events import (
    ChoiceOption,
    ComposerUserInputRequestEvent,
    CredentialAuthOption,
    CredentialRequest,
    FreeTextRequest,
    MultiChoiceRequest,
    SingleChoiceRequest,
    YesNoRequest,
)

logger = logging.getLogger(__name__)


# NOTE: plain async functions (no @tool decorator) — matches modulex's
# composer_tools.py convention. LangChain auto-wraps these into tools at
# agent build time, and the tier middleware maps tools by `__name__`, so a
# @tool-decorated closure (a StructuredTool) would be invisible to it.


async def ask_user_choice(
    question: str,
    options: list[dict],
    allow_free_text: bool = False,
    context: dict | None = None,
) -> dict:
    """Ask the user to pick ONE option from a small list (1-10 options).

    Provide a meaningful `label` and `description` for every option; no
    generic placeholders ("Option 1", "A", "X"). Skip is always available;
    on skip, fall back to a sensible default option.

    Args:
        question: prompt shown to the user (markdown supported).
        options: choice dicts, each with `value` + `label` (optional
            `description`, `icon`, `badge`); 1-10 items.
        allow_free_text: if True, FE also shows a text input so the user can
            type a custom answer (good for name/template-style questions).
        context: optional FE rendering hints.

    Returns:
        On resume `{"received": <UserInputResponse dict>}` — kind="single_choice"
        (selected_value, optional free_text) or kind="skipped".
    """
    request_id = f"choice-{uuid.uuid4().hex[:12]}"
    parsed_options = [ChoiceOption(**opt) for opt in options]
    payload = SingleChoiceRequest(
        request_id=request_id,
        message=question,
        options=parsed_options,
        allow_free_text=allow_free_text,
        required=False,  # global Skip guarantee — see docstring
        context=context,
    )
    envelope = ComposerUserInputRequestEvent(data=payload)

    logger.info(
        "[ask_user_choice] Triggering interrupt: request_id=%s, "
        "options=%d, allow_free_text=%s",
        request_id, len(parsed_options), allow_free_text,
    )
    response = interrupt(envelope.model_dump())

    return {"received": response}


async def ask_user_yes_no(
    question: str,
    yes_label: str = "Yes",
    no_label: str = "No",
    context: dict | None = None,
) -> dict:
    """Ask the user a binary yes/no question (confirmations, simple gates).

    Skip is always available; on skip treat it as the safe / no-op branch
    (typically "No" for destructive questions like "delete this?").

    Args:
        question: prompt shown to the user (markdown supported).
        yes_label: affirmative button label (default "Yes").
        no_label: negative button label (default "No").
        context: optional FE rendering hints.

    Returns:
        On resume `{"received": <UserInputResponse dict>}` — kind="yes_no"
        (answer: bool) or kind="skipped".
    """
    request_id = f"yesno-{uuid.uuid4().hex[:12]}"
    payload = YesNoRequest(
        request_id=request_id,
        message=question,
        yes_label=yes_label,
        no_label=no_label,
        required=False,  # global Skip guarantee — see docstring
        context=context,
    )
    envelope = ComposerUserInputRequestEvent(data=payload)

    logger.info(
        "[ask_user_yes_no] Triggering interrupt: request_id=%s",
        request_id,
    )
    response = interrupt(envelope.model_dump())

    return {"received": response}


async def ask_user_free_text(
    question: str,
    placeholder: str | None = None,
    multiline: bool = False,
    min_length: int = 0,
    max_length: int | None = None,
    context: dict | None = None,
) -> dict:
    """Ask the user for an open-ended text answer.

    Use ONLY when no sensible suggestions exist (secrets, free-form URLs/
    paragraphs). For name/template-style questions prefer
    `ask_user_choice(allow_free_text=True)`. Skip is always available; on
    skip, use a generated placeholder and continue.

    Args:
        question: prompt shown to the user (markdown supported).
        placeholder: hint rendered inside the empty input box.
        multiline: if True FE renders a textarea, else a single-line input.
        min_length: FE-enforced min char count (not re-validated backend-side).
        max_length: FE-enforced max char count (not re-validated backend-side).
        context: optional FE rendering hints.

    Returns:
        On resume `{"received": <UserInputResponse dict>}` — kind="free_text"
        (text: str) or kind="skipped".
    """
    request_id = f"text-{uuid.uuid4().hex[:12]}"
    payload = FreeTextRequest(
        request_id=request_id,
        message=question,
        placeholder=placeholder,
        multiline=multiline,
        min_length=min_length,
        max_length=max_length,
        required=False,  # global Skip guarantee — see docstring
        context=context,
    )
    envelope = ComposerUserInputRequestEvent(data=payload)

    logger.info(
        "[ask_user_free_text] Triggering interrupt: request_id=%s, "
        "multiline=%s, min_length=%d, max_length=%s",
        request_id, multiline, min_length, max_length,
    )
    response = interrupt(envelope.model_dump())

    return {"received": response}


async def ask_user_multi_choice(
    question: str,
    options: list[dict],
    min_selections: int = 0,
    max_selections: int | None = None,
    context: dict | None = None,
) -> dict:
    """Ask the user to pick MULTIPLE options from a list (1-20 options).

    Provide a meaningful `label` and `description` for every option. Skip is
    always available; on skip, use the empty selection or a sensible default set.

    Args:
        question: prompt shown to the user (markdown supported).
        options: choice dicts, each with `value` + `label` (optional
            `description`, `icon`, `badge`); 1-20 items.
        min_selections: FE-enforced min selected count (not re-validated backend-side).
        max_selections: FE-enforced max selected count.
        context: optional FE rendering hints.

    Returns:
        On resume `{"received": <UserInputResponse dict>}` — kind="multi_choice"
        (selected_values: list[str]) or kind="skipped".
    """
    request_id = f"multi-{uuid.uuid4().hex[:12]}"
    parsed_options = [ChoiceOption(**opt) for opt in options]
    payload = MultiChoiceRequest(
        request_id=request_id,
        message=question,
        options=parsed_options,
        min_selections=min_selections,
        max_selections=max_selections,
        required=False,  # global Skip guarantee — see docstring
        context=context,
    )
    envelope = ComposerUserInputRequestEvent(data=payload)

    logger.info(
        "[ask_user_multi_choice] Triggering interrupt: request_id=%s, "
        "options=%d, min_selections=%d, max_selections=%s",
        request_id, len(parsed_options), min_selections,
        max_selections,
    )
    response = interrupt(envelope.model_dump())

    return {"received": response}


async def request_credential(
    integration_name: str,
    integration_display_name: str,
    auth_options: list[CredentialAuthOption],
    integration_logo: str | None = None,
    pending_node_name: str | None = None,
    required: bool = False,
    context: dict | None = None,
) -> dict:
    """Ask the user to add a credential for an integration the workflow needs
    but isn't configured yet. The user picks an auth_type, completes the OAuth
    popup or form, and composer resumes automatically with the new credential_id.

    Args:
        integration_name: canonical integration slug (e.g. "slack").
        integration_display_name: human-readable name for the popup header.
        auth_options: one CredentialAuthOption per supported auth_type the user
            can pick. For auth_type="oauth2" you MUST set oauth_initiate_endpoint
            (full URL the FE opens). >=1 required.
        integration_logo: optional logo URL for the popup.
        pending_node_name: optional workflow-node name shown as context.
        required: default False -> FE shows an inline "Skip for now" button. Set
            True only when the workflow truly cannot proceed without it (rare).
        context: optional FE rendering hints.

    Returns:
        On resume `{"received": <UserInputResponse dict>}` — kind one of
        "credential_added" (credential_id, integration_name, auth_type),
        "credential_failed" (error_code, error_message, retryable), or "skipped".
    """
    # Tolerate BOTH shapes: with the typed signature LangChain hands us
    # CredentialAuthOption instances, but a raw list[dict] (e.g. a direct call or
    # an older caller) must still work. CredentialAuthOption(**instance) would crash.
    parsed_auth_options = [
        o if isinstance(o, CredentialAuthOption) else CredentialAuthOption(**o)
        for o in auth_options
    ]

    # Wire schema marks oauth_initiate_endpoint Optional (form-based
    # auth_types don't need it), but for an oauth2 option the FE has
    # nowhere to open the popup without it. Enforce here so the LLM
    # corrects mid-stream rather than emitting a half-baked
    # CredentialRequest that the FE has to error-handle.
    for opt in parsed_auth_options:
        if opt.auth_type == "oauth2" and not opt.oauth_initiate_endpoint:
            raise ValueError(
                f"auth_option for integration='{integration_name}' has "
                f"auth_type='oauth2' but no 'oauth_initiate_endpoint'. "
                f"Provide the full URL the FE should open to start "
                f"the OAuth flow."
            )

    request_id = f"cred-{uuid.uuid4().hex[:12]}"
    payload = CredentialRequest(
        request_id=request_id,
        message=(
            f"Add a credential for **{integration_display_name}** "
            f"to continue."
        ),
        integration_name=integration_name,
        integration_display_name=integration_display_name,
        integration_logo=integration_logo,
        auth_options=parsed_auth_options,
        pending_node_name=pending_node_name,
        required=required,
        context=context,
    )
    envelope = ComposerUserInputRequestEvent(data=payload)

    logger.info(
        "[request_credential] Triggering interrupt: request_id=%s, "
        "integration=%s, auth_options=%d (types=%s), required=%s",
        request_id, integration_name, len(parsed_auth_options),
        [o.auth_type for o in parsed_auth_options], required,
    )
    response = interrupt(envelope.model_dump())

    return {"received": response}
