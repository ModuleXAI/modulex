"""Assistant endpoints — an agentic chat served to a project's external end-users.

Reuses the composer factory, executor model wiring and prompt caching. What is
NOT reused is the built-in ``assistant`` toolset: it hands out org-wide
knowledge search and org-wide file reads (composer_tools.py), both scoped by
``organization_id`` alone. An external end-user of one project reaching those
would read every knowledge base and every file in the whole organization.

So the toolset here is DENY-BY-DEFAULT and assembled from the org admin's
explicit grants on the endpoint:

    assistant_config = {
        "system_prompt": "...",
        "knowledge_base_ids": ["..."],     # omitted/empty => no knowledge access
        "integrations": ["firecrawl"],     # implied by the credential allowlist
    }

Credentials come from ``project_endpoint_credentials`` — never from the external
user, who cannot supply any — and each is PINNED at resolution time so an
integration without an org default cannot silently fall back to any other valid
credential.

HITL is disabled: there is no ModuleX human to answer, so an action that hits
the catastrophe floor is refused rather than paused behind a 7-day sentinel.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.credential import OrganizationIntegrationCredential
from app.models.project import (
    ProjectAssistantChat,
    ProjectAssistantMessage,
    ProjectEndpoint,
    ProjectEndpointCredential,
)

logger = logging.getLogger(__name__)

PROJECT_ASSISTANT_PROFILE = "project_assistant"

BASE_SYSTEM_PROMPT = (
    "You are an assistant embedded in a customer's product. Answer the end-user's "
    "question using only the tools you have been given. You are speaking to an "
    "external end-user, not to an operator: never mention internal configuration, "
    "credentials, other customers, or tooling you do not have.\n\n"
    # There is no approval dialog and no form on this surface — no interrupt
    # machinery at all. The conversation IS the channel, and it is durable per
    # end-user, so a question asked in a reply gets answered by their next
    # message. Saying so keeps the model from stalling for an interface that
    # will never appear.
    "When you need something from the end-user — a missing detail, a choice "
    "between options — ask for it in your reply and stop there. Their next "
    "message is the answer. There is no separate approval dialog, form or "
    "button on this surface; the conversation is the only channel you have."
)


@dataclass(frozen=True, slots=True)
class AssistantGrant:
    """The capability envelope an endpoint's assistant runs inside."""

    allowed_integrations: frozenset
    credential_ids: dict
    knowledge_base_ids: tuple
    system_prompt: str
    max_iterations: int = 12
    # {integration_name: {arg: literal}} — placeholders already resolved against
    # THIS request's end-user. See resolve_pinned_arguments.
    pinned_arguments: dict = field(default_factory=dict)
    # Scoped file access, off unless the admin turned it on.
    files_enabled: bool = False

    @property
    def has_tools(self) -> bool:
        return bool(self.allowed_integrations) or bool(self.knowledge_base_ids)


class PinnedArgumentError(ValueError):
    """The endpoint's pinned-argument configuration cannot be resolved."""


# The catalogue, with its copy, owned HERE and served to the UI. The frontend
# previously hardcoded both the tokens and the wording; a third placeholder would
# have shipped invisible, and the explanation an admin reads would have been
# written by whoever built the form rather than by whoever knows what it means.
PINNED_ARGUMENT_PLACEHOLDERS = (
    {
        "token": "{external_subject}",
        "label": "The end-user's ID from your identity provider",
        "description": (
            "The `sub` claim on their verified token — the same identifier your own "
            "system knows them by. Use this when the customer's data is keyed on it."
        ),
    },
    {
        "token": "{external_user_id}",
        "label": "ModuleX's own ID for this end-user",
        "description": (
            "The row id ModuleX assigns the first time this person calls the project. "
            "Stable, but meaningless outside ModuleX — prefer the identity provider's "
            "ID unless you are pinning against ModuleX's own storage."
        ),
    },
)

# Derived, so the resolver and the catalogue cannot disagree about what exists.
_PINNED_PLACEHOLDERS = tuple(
    entry["token"].strip("{}") for entry in PINNED_ARGUMENT_PLACEHOLDERS
)


def resolve_pinned_arguments(
    raw: Any, *, external_subject: str, external_user_id: Any
) -> dict:
    """Substitute the CALLING end-user's identity into the endpoint's pins.

    Shape is ``{integration_name: {argument: value}}``. A string value may embed
    ``{external_subject}`` (the identity provider's ``sub``) or
    ``{external_user_id}`` (our own row id); every other value passes through.

    This is what turns the organization's credential into a per-end-user scope.
    The credential reaches the customer's whole dataset; pinning
    ``customer_ref = {external_subject}`` means "delete my appointment" and
    "delete every appointment" become the same call — one that can only touch
    the caller's own rows.

    Fails CLOSED, deliberately. An unresolved placeholder would be sent onward
    as the literal text ``{customer_id}``, and a remote API that does not
    recognise a filter value very often IGNORES it rather than rejecting it —
    silently turning a scoped query into an unscoped one. An empty resolution is
    refused for the same reason: an empty scope is not a scope.
    """
    if not raw:
        return {}
    if not isinstance(raw, dict):
        raise PinnedArgumentError("pinned_arguments must be an object keyed by integration")

    available = {
        "external_subject": str(external_subject or ""),
        "external_user_id": str(external_user_id or ""),
    }
    substitutions = {name: available[name] for name in _PINNED_PLACEHOLDERS}

    resolved: dict = {}
    for integration, arguments in raw.items():
        if not isinstance(arguments, dict):
            raise PinnedArgumentError(
                f"pinned_arguments['{integration}'] must be an object of argument names"
            )
        pinned: dict = {}
        for name, value in arguments.items():
            key = str(name).strip()
            if not key:
                raise PinnedArgumentError(
                    f"pinned_arguments['{integration}'] has an empty argument name"
                )
            pinned[key] = _resolve_pinned_value(
                value,
                substitutions=substitutions,
                where=f"pinned_arguments['{integration}']['{key}']",
            )
        if pinned:
            resolved[str(integration)] = pinned
    return resolved


def _resolve_pinned_value(value: Any, *, substitutions: dict, where: str) -> Any:
    """Substitute inside strings at ANY depth, and refuse what did not resolve.

    Recursion is load-bearing, not tidiness. The first version only substituted
    top-level strings, so a nested value like ``{"filter": {"user":
    "{external_subject}"}}`` reached the third-party API as the literal text
    ``{external_subject}`` — precisely the unscoped-query failure the top-level
    check exists to prevent, one level down where the check could not see it.
    """
    if isinstance(value, str):
        for placeholder, replacement in substitutions.items():
            value = value.replace("{" + placeholder + "}", replacement)
        # Trimmed AFTER substitution: a leading space in a resolved filter value
        # is invisible in the admin UI and breaks matching silently.
        value = value.strip()
        if "{" in value or "}" in value:
            raise PinnedArgumentError(
                f"{where} has an unresolved placeholder; only {_PINNED_PLACEHOLDERS} "
                "are available"
            )
        if not value:
            raise PinnedArgumentError(
                f"{where} resolved to an empty string; an empty scope is not a scope"
            )
        return value
    if isinstance(value, dict):
        return {
            str(key): _resolve_pinned_value(
                item, substitutions=substitutions, where=f"{where}['{key}']"
            )
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [
            _resolve_pinned_value(
                item, substitutions=substitutions, where=f"{where}[{index}]"
            )
            for index, item in enumerate(value)
        ]
    return value


def validate_pinned_arguments_config(raw: Any) -> None:
    """Save-time check, raising PinnedArgumentError on a bad configuration.

    Runs the RUNTIME resolver with stand-in identity values rather than
    reimplementing its rules, so the two can never disagree about what is valid.
    Without this the admin's typo saves cleanly and only surfaces when a real
    end-user calls the endpoint — at which point the failure is theirs to
    experience and the admin's to not understand.
    """
    resolve_pinned_arguments(
        raw,
        external_subject="pinned-argument-validation",
        external_user_id="pinned-argument-validation",
    )


async def load_grant(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID,
    endpoint: ProjectEndpoint,
    external_subject: str,
    external_user_id: Any,
) -> AssistantGrant:
    """Resolve the endpoint's allowlist into a capability envelope.

    The join back to ``organization_integration_credentials`` is filtered by
    organization: ``project_endpoint_credentials.credential_id`` is the one FK in
    the schema whose key cannot carry ``organization_id``, so this is where a
    stale or cross-tenant grant is dropped.
    """
    rows = (
        await db.execute(
            select(
                OrganizationIntegrationCredential.credential_id,
                OrganizationIntegrationCredential.integration_name,
            )
            .join(
                ProjectEndpointCredential,
                ProjectEndpointCredential.credential_id
                == OrganizationIntegrationCredential.credential_id,
            )
            .where(
                ProjectEndpointCredential.endpoint_id == endpoint.id,
                ProjectEndpointCredential.organization_id == organization_id,
                OrganizationIntegrationCredential.organization_id == organization_id,
            )
        )
    ).all()

    credential_ids: dict[str, str] = {}
    integrations: set[str] = set()
    for credential_id, integration_name in rows:
        integrations.add(integration_name)
        # First grant wins per integration; the admin UI grants one each.
        credential_ids.setdefault(integration_name, str(credential_id))

    config = endpoint.assistant_config or {}
    raw_kbs = config.get("knowledge_base_ids") or []
    knowledge_base_ids = tuple(str(k) for k in raw_kbs if str(k).strip())
    # The ADMIN's addition only — no longer a substitute for the base. See
    # build_system_prompt: the base carries the boundary rules that protect the
    # customer's end-users, and an operator writing a persona should not be able
    # to delete them by accident.
    admin_prompt = str(config.get("system_prompt") or "").strip()[:8000]

    return AssistantGrant(
        allowed_integrations=frozenset(integrations),
        credential_ids=credential_ids,
        knowledge_base_ids=knowledge_base_ids,
        system_prompt=admin_prompt,
        max_iterations=int(config.get("max_iterations") or 12),
        files_enabled=bool(config.get("files_enabled")),
        pinned_arguments=resolve_pinned_arguments(
            config.get("pinned_arguments"),
            external_subject=external_subject,
            external_user_id=external_user_id,
        ),
    )


def build_tools(
    *,
    organization_id: str,
    endpoint_id: str,
    db_session_maker: Any,
    grant: AssistantGrant,
    chat_id: Optional[str] = None,
    project_id: Optional[uuid.UUID] = None,
    external_user_id: Optional[uuid.UUID] = None,
    project_storage_limit: Optional[int] = None,
    per_user_storage_limit: Optional[int] = None,
) -> list:
    """Assemble the endpoint's toolset. Nothing is included by default."""
    from app.services.composer.composer_exec_tools import create_execution_tools

    tools: list = []

    if grant.allowed_integrations:
        tools.extend(
            create_execution_tools(
                organization_id=organization_id,
                # The endpoint is the execution subject for org credential
                # resolution — never the external end-user, who is not a
                # ModuleX identity at all.
                user_id=endpoint_id,
                db_session_maker=db_session_maker,
                composer_chat_id=chat_id,
                profile=PROJECT_ASSISTANT_PROFILE,
                allowed_integrations=grant.allowed_integrations,
                credential_ids=grant.credential_ids,
                # No human can approve on this surface.
                hitl_enabled=False,
                # Scopes each call to the end-user who made it. Already resolved
                # against this request's verified subject — the model never sees
                # an unbound placeholder and cannot override the result.
                pinned_arguments=grant.pinned_arguments,
            )
        )

    if grant.knowledge_base_ids:
        tools.extend(
            _scoped_knowledge_tools(
                organization_id=organization_id,
                db_session_maker=db_session_maker,
                knowledge_base_ids=grant.knowledge_base_ids,
            )
        )

    if grant.files_enabled and project_id is not None and external_user_id is not None:
        from app.services.projects.files import create_file_tools

        tools.extend(
            create_file_tools(
                organization_id=organization_id,
                project_id=project_id,
                external_user_id=external_user_id,
                project_limit=project_storage_limit,
                per_user_limit=per_user_storage_limit,
                db_session_maker=db_session_maker,
            )
        )

    # Deliberately absent: ORG-WIDE file tools, workflow CRUD/run tools, and the
    # HITL ask_user_*/request_credential family. The file tools above are a
    # different thing entirely — scoped to one external end-user, with no folder
    # concept and therefore nothing to escape through.
    return tools


def _tool_name(tool: Any) -> str:
    return str(getattr(tool, "name", "") or getattr(tool, "__name__", "") or "")


def build_system_prompt(*, grant: AssistantGrant, tools: list) -> str:
    """The prompt the agent runs on, derived from the tools it was actually handed.

    Composed HERE, beside build_tools, so the inventory the model is told about
    and the tools it is given cannot drift apart. That drift is precisely what
    shipped: this surface fell back to the in-app assistant's prompt, which opens
    "You are the ModuleX Assistant", names fourteen tools, and mentions ModuleX
    three times — while build_tools handed over an empty list. A customer's own
    end-users were being told about a vendor they have no relationship with, and
    about capabilities that were not there.

    The admin's prompt is APPENDED, never substituted. The base carries the
    boundary rules that protect those end-users; a persona should not be able to
    delete them by accident.
    """
    names = sorted({_tool_name(tool) for tool in tools} - {""})
    if names:
        inventory = "You have exactly these tools, and no others: " + ", ".join(names) + "."
    else:
        inventory = (
            "You have NO tools on this endpoint. Answer from the conversation alone, "
            "and say plainly when something is outside what you can do rather than "
            "describing an action you cannot take."
        )

    parts = [BASE_SYSTEM_PROMPT, inventory]

    if grant.pinned_arguments:
        # Told, not hidden. The runtime enforces these regardless, but a model
        # that does not know a value is fixed will ask the end-user for it, or
        # keep retrying with its own guess and reporting failure.
        scoped = "; ".join(
            f"{integration} ({', '.join(sorted(arguments))})"
            for integration, arguments in sorted(grant.pinned_arguments.items())
        )
        parts.append(
            "These calls are already scoped to the person you are talking to — "
            f"{scoped}. Those arguments are set for you and cannot be changed; do "
            "not ask the end-user for them and do not supply your own. You can "
            "only ever reach that person's own data, so you never need to ask "
            "them to identify themselves."
        )

    if grant.system_prompt:
        parts.append(grant.system_prompt)
    return "\n\n".join(parts)


def _scoped_knowledge_tools(
    *, organization_id: str, db_session_maker: Any, knowledge_base_ids: tuple
) -> list:
    """Knowledge search restricted to the knowledge bases the admin granted.

    The composer's knowledge tools are org-wide; this wrapper refuses any KB id
    outside the grant so an external end-user cannot enumerate or read the
    organization's other collections.
    """
    from app.services.composer.composer_knowledge_tools import create_knowledge_tools

    allowed = {str(k) for k in knowledge_base_ids}
    underlying = create_knowledge_tools(
        organization_id=organization_id, db_session_maker=db_session_maker
    )
    by_name = {getattr(tool, "__name__", ""): tool for tool in underlying}

    # Matching by name is how this broke: the wrapper looked for
    # "search_knowledge_base" while the tool is called "search_knowledge", so
    # search was silently dropped and granting a knowledge base did nothing at
    # all. Dropping an unrecognized tool is the right SECURITY default, but it
    # made a total capability loss look like normal operation — so a missing
    # expected name is now loud instead.
    missing = {"list_knowledge_bases", "search_knowledge"} - by_name.keys()
    if missing:
        raise RuntimeError(
            "composer knowledge tools changed shape; the Projects scoping wrapper "
            f"cannot find {sorted(missing)}. Update _scoped_knowledge_tools rather "
            "than letting the endpoint serve a silently half-scoped toolset."
        )

    return [
        _restrict_listing(by_name["list_knowledge_bases"], allowed),
        _restrict_search(by_name["search_knowledge"], allowed),
    ]


def _knowledge_base_id(entry: Any) -> str:
    """Read a listing entry's id.

    The upstream payload key is ``knowledge_base_id``; the wrapper originally
    read ``id``, so ``str(None)`` was compared against the allowlist and EVERY
    granted knowledge base was filtered out. Both spellings are accepted because
    they denote the same thing and the upstream shape has already moved once.
    """
    if not isinstance(entry, dict):
        return ""
    for key in ("knowledge_base_id", "id"):
        value = entry.get(key)
        if value:
            return str(value)
    return ""


def _restrict_listing(tool, allowed: set):
    async def list_knowledge_bases() -> dict:
        """List the knowledge bases available to this endpoint."""
        result = await tool()
        if not isinstance(result, dict):
            return result
        items = result.get("knowledge_bases")
        if not isinstance(items, list):
            return result

        kept = [entry for entry in items if _knowledge_base_id(entry) in allowed]
        # `count` is RECOMPUTED, never passed through. Upstream sets it to the
        # organization's total, so forwarding it told an external end-user how
        # many collections the organization has — a filtered list beside an
        # unfiltered count is worse than useless, it is a disclosure.
        return {**result, "knowledge_bases": kept, "count": len(kept)}

    return list_knowledge_bases


def _restrict_search(tool, allowed: set):
    # Signature mirrors the underlying tool exactly — name, parameter order and
    # `top_k`. The original declared `limit`, which would have raised TypeError
    # the moment it was reachable at all.
    async def search_knowledge(query: str, knowledge_base_id: str, top_k: int = 5) -> dict:
        """Search one of the knowledge bases available to this endpoint."""
        if str(knowledge_base_id) not in allowed:
            return {
                "status": "error",
                "error": "That knowledge base is not available on this endpoint.",
            }
        return await tool(query=query, knowledge_base_id=knowledge_base_id, top_k=top_k)

    return search_knowledge


async def get_or_create_chat(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID,
    project_id: uuid.UUID,
    endpoint_id: uuid.UUID,
    external_user_id: uuid.UUID,
) -> ProjectAssistantChat:
    """One durable conversation per (endpoint, external end-user).

    The row id doubles as the LangGraph thread_id, so a returning end-user keeps
    their own isolated memory and can never see another's.
    """
    existing = (
        await db.execute(
            select(ProjectAssistantChat).where(
                ProjectAssistantChat.organization_id == organization_id,
                ProjectAssistantChat.project_id == project_id,
                ProjectAssistantChat.endpoint_id == endpoint_id,
                ProjectAssistantChat.external_user_id == external_user_id,
                ProjectAssistantChat.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    statement = (
        pg_insert(ProjectAssistantChat)
        .values(
            id=uuid.uuid4(),
            organization_id=organization_id,
            project_id=project_id,
            endpoint_id=endpoint_id,
            external_user_id=external_user_id,
        )
        .on_conflict_do_nothing(
            index_elements=["endpoint_id", "external_user_id"],
            # LOAD-BEARING. The matching unique index is PARTIAL — it carries
            # `WHERE deleted_at IS NULL`, so a soft-deleted chat does not block a
            # new one. Postgres cannot infer a partial index from a column list
            # alone; the predicate has to be restated here or the statement dies
            # at execution time with "there is no unique or exclusion constraint
            # matching the ON CONFLICT specification". No amount of unit testing
            # catches it, because the failure lives in the index definition.
            index_where=ProjectAssistantChat.deleted_at.is_(None),
        )
    )
    await db.execute(statement)
    await db.commit()
    return (
        await db.execute(
            select(ProjectAssistantChat).where(
                ProjectAssistantChat.endpoint_id == endpoint_id,
                ProjectAssistantChat.external_user_id == external_user_id,
                ProjectAssistantChat.deleted_at.is_(None),
            )
        )
    ).scalar_one()


async def record_message(
    db: AsyncSession,
    *,
    chat_id: uuid.UUID,
    role: str,
    content: Any,
    run_id: Optional[str] = None,
    request_log_id: Optional[uuid.UUID] = None,
) -> None:
    db.add(
        ProjectAssistantMessage(
            chat_id=chat_id,
            role=role,
            content=content if isinstance(content, (dict, list)) else {"text": str(content)},
            run_id=run_id,
            request_log_id=request_log_id,
        )
    )
    await db.commit()
