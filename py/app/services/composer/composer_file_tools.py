"""Organization file tools for the composer and assistant agents.

Five closures over the org's durable file store: find, list a folder, read, create, append. They let
the agent answer "where is cv_resume.md", read it into its reasoning, and write its output back —
against the SAME `FileService` the Files workflow node and the Files UI use, so accounting, quota
and tenancy are enforced in exactly one place rather than re-implemented per surface.

Three properties worth stating up front, because each is a trap this module had to design around:

  1. NAMESPACED TOOL NAMES. The composer profile already carries deepagents' `FilesystemMiddleware`,
     which contributes tools literally named `read_file`, `write_file`, `ls`, `glob`, `grep` for the
     agent's own scratchpad. `ToolNode` keys tools by name in a plain dict, so a duplicate silently
     overwrites — one implementation wins and the other's injected prompt still advertises it.
     Worse, the assistant profile has NO FilesystemMiddleware, so the same bare name would mean
     different things on the two surfaces. Everything here is `*_org_*`: the scratchpad and the
     organization's durable files are genuinely different stores and must never be confused.

  2. APPROVAL BEFORE MUTATION, AND NOTHING BEFORE THE INTERRUPT THAT MUTATES. `interrupt()` does not
     resume in the middle of the function — LangGraph RE-EXECUTES the tool coroutine from its first
     line and matches the stored resume value positionally. Anything before the interrupt therefore
     runs twice, so it must be side-effect-free, and the gate DECISION must be identical on both
     runs. A gate like "ask only if the file already exists" would re-read mutable state; if it
     flipped, the tool would skip `interrupt()`, never consume the stored answer, and mutate
     UNAPPROVED. `_requires_approval` reads only the tool name and the profile.

  3. OUTPUT TRUNCATION. `read_text_content` will hand back up to 5 MiB. That is fine for a workflow
     node and catastrophic here: a tool result re-enters the agent context AND is written into the
     LangGraph checkpoint row on every step.

Tenancy needs no work in this module: every `FileService`/`FolderService` entry point is org-pinned
and a foreign id is indistinguishable from a missing one. The one rule is that no tool may accept a
raw storage `key` — the org-prefix assertion is the only guard on that path.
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

logger = logging.getLogger(__name__)

# Cap on file text handed back to the agent. Mirrors composer_exec_tools._MAX_RESULT_CHARS: the
# result is both prompt input and checkpoint payload, so the ceiling protects the context window
# and the Postgres row equally.
_MAX_FILE_CHARS = 8000

# Hard ceiling on rows returned to the agent. `limit` is an argument the MODEL emits, so it is
# influenced by anything the model has read — including the contents of a file this very module
# handed it. Without a clamp, "list everything" is one hallucinated (or injected) integer away, and
# the result is both re-fed as context and written into the checkpoint row on the next step. The
# file-bytes ceiling above is pointless if the row count is unbounded.
#
# Imported rather than redefined so the agent tools and the workflow node cannot drift apart.
from app.services.storage.file_service import MAX_LIST_LIMIT as _MAX_LIST_LIMIT

# Above this share of U+FFFD, the "text" is really binary that slipped past the content-type check
# (content_type is client-supplied at upload, so it is a hint, not evidence). Returning pages of
# replacement characters is worse than refusing: it looks like content, so the model reasons over
# it. Set well above any legitimate text — a real document with a few bad bytes stays readable.
_MOJIBAKE_REFUSAL_RATIO = 0.10


def _clamp_limit(limit: Any, default: int) -> int:
    """Bound a model-supplied row limit. A non-integer falls back to the default rather than 500ing."""
    try:
        parsed = int(limit)
    except (TypeError, ValueError):
        return default
    return max(1, min(parsed, _MAX_LIST_LIMIT))


def _safe_label(text: str, limit: int = 120) -> str:
    """Neutralize a filename for display inside an approval card.

    The card is a CONSENT surface rendered as markdown, and the name in it comes from whoever
    uploaded the file — or from the model. A name like "notes.md** — or click Cancel to **" would
    let the card's own emphasis be reshaped around text the user never wrote. Backticks, asterisks
    and newlines are the characters that can restructure it, so they go.
    """
    cleaned = "".join(" " if ch in "\r\n\t" else ch for ch in (text or ""))
    cleaned = cleaned.translate(str.maketrans("", "", "`*_[]()#"))
    cleaned = cleaned.strip()
    return (cleaned[:limit] + "…") if len(cleaned) > limit else (cleaned or "(unnamed)")

# Content types whose bytes are not text. Reading one through a lossy UTF-8 decode yields pages of
# replacement characters — worse than useless, because it looks like content and the model will try
# to reason over it.
_BINARY_TYPE_PREFIXES = ("image/", "audio/", "video/", "font/")
_BINARY_TYPES = {
    "application/pdf",
    "application/zip",
    "application/octet-stream",
    "application/x-tar",
    "application/gzip",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "application/msword",
    "application/vnd.ms-excel",
    "application/vnd.ms-powerpoint",
}


def _is_binary(content_type: Optional[str]) -> bool:
    ct = (content_type or "").split(";")[0].strip().lower()
    return ct in _BINARY_TYPES or ct.startswith(_BINARY_TYPE_PREFIXES)


# Tools that mutate the organization's files. Every one of them gates, on every chat surface.
_MUTATING_TOOLS = frozenset({"write_org_file", "append_org_file"})


def _requires_approval(tool_name: str, profile: str) -> bool:
    """Whether this operation must pause for an explicit user yes/no.

    The rule is about WHERE THE AUTHORIZATION COMES FROM, not about how destructive the operation
    is. In chat — either profile — the LLM decides at run time what to write, so the approval card
    is the only moment a human sees the mutation before it happens. Every mutation therefore gates
    on both profiles; reads never do.

    The contrast that makes this coherent is the Files WORKFLOW NODE, which has no approval path at
    all and must not grow one. There the user authorized the write at DESIGN time, by placing the
    node and saving the workflow; re-asking on every run would be friction, and a scheduled run has
    nobody to ask, so a gate would simply block it. A user who wants a pause before a workflow file
    write places an Interrupt node ahead of the Files node — that mechanism already exists.

    Deliberately NOT `tool_exec_gating.requires_approval`: that gate is keyed on
    ``integration:action`` pairs from the integration catalog, and native file operations are not in
    the catalog. Feeding it a synthetic integration name would put a fake entry in a frozen,
    PR-reviewed allowlist's decision path.

    MUST stay a pure function of its arguments — see property 2 in the module docstring. Reading
    any mutable state here would let the answer differ between the first pass and the post-resume
    re-run, and a gate that flips to False on the re-run mutates WITHOUT consuming the approval.
    """
    return tool_name in _MUTATING_TOOLS


async def _ask_approval(*, tool_name: str, message: str, context: Dict[str, Any]) -> bool:
    """Pause the run for a yes/no. Same envelope + response contract as execute_integration_tool.

    Returns True only on an explicit yes — a skipped or malformed answer is a no, so the failure
    mode of a confused frontend is "nothing happened", not "it wrote anyway".
    """
    request_id = f"file-{uuid.uuid4().hex[:12]}"
    payload = YesNoRequest(
        request_id=request_id,
        message=message,
        yes_label="Do it",
        no_label="Cancel",
        required=False,  # Skip == do not run (safe default)
        context={"action": tool_name, **context},
    )
    logger.info("[%s] approval interrupt request_id=%s", tool_name, request_id)
    response = interrupt(ComposerUserInputRequestEvent(data=payload).model_dump())
    return (
        isinstance(response, dict)
        and response.get("kind") == "yes_no"
        and response.get("answer") is True
    )


def _file_row(row: Dict[str, Any], folder_path: Optional[str] = None) -> Dict[str, Any]:
    """The agent-facing view of a file. Never exposes the storage key."""
    out = {
        "file_id": row["id"],
        "name": row["original_name"],
        "size_bytes": row["size"],
        "type": row["content_type"],
    }
    if folder_path is not None:
        out["folder_path"] = folder_path
    return out


def _service_error(exc: Exception) -> Dict[str, Any]:
    """Map a FileService exception onto the tool `status` vocabulary the agent already knows.

    The service's exceptions carry a stable ``.code`` (added for the workflow node's node_error
    events); reusing it here means the agent and the canvas describe the same failure identically.
    """
    from app.services.storage.file_service import (
        FileQuotaExceededError,
        FileServiceError,
    )

    code = getattr(exc, "code", None)
    if isinstance(exc, FileQuotaExceededError):
        return {
            "status": "storage_full",
            "reason": code,
            "message": str(exc),
            "limit_bytes": exc.limit,
            "used_bytes": exc.current,
        }
    if isinstance(exc, FileServiceError):
        # Written by us, for a user to read — safe to relay.
        return {"status": "error", "reason": code, "error": str(exc)[:300]}
    # Anything else is a driver or SDK error, whose text can carry SQL fragments, a blob account
    # URL or a storage key. This lands in the chat transcript, so it gets logged and generalized
    # rather than echoed. The agent cannot act on the detail anyway.
    logger.warning("[composer_file_tools] unexpected failure", exc_info=exc)
    return {
        "status": "error",
        "error": "The file operation failed unexpectedly. Tell the user and do not retry blindly.",
    }


def create_file_tools(
    organization_id: str,
    user_id: str,
    db_session_maker: Any,
    composer_chat_id: Optional[str] = None,
    profile: str = "composer",
) -> List[Callable]:
    """Build the organization-file tools bound to this org/user/profile context.

    `profile` selects the mutation-approval policy — see `_requires_approval`.

    `composer_chat_id` is accepted for symmetry with the other tool factories and is deliberately
    unused: it exists there to attribute CREDENTIAL usage per chat, and a native file operation
    consumes no credential. Storage bytes are billed to the organization inside FileService.
    """

    # `user_id` is only ever attribution; tenancy comes from organization_id on every call. The
    # equality guard mirrors the workflow node's: organization_files.user_id is a foreign key to
    # users, and some run contexts pass an organization id in that slot.
    author_id = user_id if user_id and str(user_id) != str(organization_id) else None

    async def _folder_index(db) -> List[Dict[str, Any]]:
        """Every live folder with its materialized path, in one query."""
        from app.services.storage.folder_service import FolderService

        return await FolderService(db).list_folders(organization_id, scope="active")

    def _path_by_id(folders: List[Dict[str, Any]]) -> Dict[str, str]:
        return {f["id"]: "/" + f["path"] for f in folders}

    async def _resolve_folder(db, folder: str) -> Dict[str, Any]:
        """Resolve a folder id OR a case-insensitive name/path to a folder id.

        Returns ``{"folder_id": str}`` or a structured problem the agent can act on. Ambiguity is
        reported WITH the candidates rather than silently picking the first match: two folders
        named "reports" under different parents are a question for the user, and guessing would
        write a file somewhere they cannot find.
        """
        folders = await _folder_index(db)
        needle = (folder or "").strip().strip("/").lower()
        if not needle or needle in ("root", "top", "top level", "/"):
            # The top level is a real place — it is where write_org_file puts a file with no
            # folder — but it has no folder row, so it needs its own answer rather than an error.
            return {"folder_id": None}

        by_id = {f["id"]: f for f in folders}
        if folder in by_id:
            return {"folder_id": folder}

        matches = [
            f for f in folders
            if f["name"].strip().lower() == needle or f["path"].strip().lower() == needle
        ]
        if len(matches) == 1:
            return {"folder_id": matches[0]["id"]}
        if not matches:
            return {
                "status": "not_found",
                "error": f"No folder named '{folder}'.",
                "available_folders": [
                    {"folder_id": f["id"], "name": f["name"], "path": "/" + f["path"]}
                    for f in folders[:50]
                ],
            }
        return {
            "status": "ambiguous",
            "error": (
                f"{len(matches)} folders are named '{folder}'. Ask the user which one, "
                f"then pass its folder_id."
            ),
            "candidates": [
                {"folder_id": f["id"], "name": f["name"], "path": "/" + f["path"]}
                for f in matches
            ],
        }

    # ------------------------------------------------------------------ discovery

    async def find_org_files(name_query: str, limit: int = 20) -> Dict[str, Any]:
        """Find files in the ORGANIZATION'S file storage by name.

        Use this whenever the user refers to one of their files by name rather than by id
        ("where is cv_resume.md", "open the resume", "the Q3 report"). Matches any file whose
        name CONTAINS the query, case-insensitively. Returns each match with its file_id, the
        folder it lives in, its size and type — pass a returned file_id to read_org_file or
        append_org_file.

        This searches the user's durable organization files, NOT your own scratchpad workspace.

        Args:
            name_query: part of the file name to look for, e.g. "resume" or "report.md".
            limit: maximum matches to return (default 20, capped at 200). If the result says it
                was truncated, narrow name_query rather than raising this.
        """
        from app.services.storage.file_service import FileService

        if not (name_query or "").strip():
            # An empty search returns zero rows, and reporting that as "no matches" would tell the
            # user they have no files. Say what actually went wrong so the agent can ask.
            return {"status": "error",
                    "error": "name_query is empty. Provide part of the file's name to search for."}

        limit = _clamp_limit(limit, 20)
        try:
            async with db_session_maker() as db:
                result = await FileService(db).search_files_by_name(
                    organization_id=organization_id, query=name_query, limit=limit
                )
                paths = _path_by_id(await _folder_index(db))
        except Exception as exc:  # noqa: BLE001
            return _service_error(exc)

        items = result["items"]
        return {
            "status": "ok",
            "files": [
                _file_row(r, folder_path=paths.get(r["folder_id"], "/") if r["folder_id"] else "/")
                for r in items
            ],
            "count": len(items),
            "total_matches": result["total"],
            **(
                # Deliberately does NOT say "raise limit" — there is a hard ceiling, so that
                # advice would send the model into a retry that returns the same rows.
                {"note": f"Showing {len(items)} of {result['total']} matches. "
                         f"Narrow the query to see the rest."}
                if result["total"] > len(items) else {}
            ),
        }

    async def list_org_folder_files(folder: str, limit: int = 50) -> Dict[str, Any]:
        """List the files inside ONE folder of the organization's file storage.

        Use this when the user refers to a folder rather than a file ("what's in the ahmed_bey
        folder", "list the contracts folder"). `folder` accepts either a folder name (matched
        case-insensitively, or a full path like "clients/ahmed_bey") or a folder_id. Pass "root"
        for the top level — the files that are not in any folder, which is where write_org_file
        puts a file when no folder is given.

        If the name matches several folders you get status="ambiguous" plus the candidates — ask
        the user which one and call again with the folder_id. If it matches none you get
        status="not_found" plus the org's folders, so you can suggest the closest.

        Args:
            folder: folder name, path, folder_id, or "root" for the top level.
            limit: maximum files to return (default 50, capped at 200).
        """
        from app.services.storage.file_service import FileService

        limit = _clamp_limit(limit, 50)
        try:
            async with db_session_maker() as db:
                resolved = await _resolve_folder(db, folder)
                if "folder_id" not in resolved:
                    return resolved
                folder_id = resolved["folder_id"]
                result = await FileService(db).list_files(
                    organization_id, scope="active",
                    folder_id=uuid.UUID(folder_id) if folder_id else None,
                    limit=limit,
                    # folder_id=None means EVERY folder, so the top level needs saying explicitly.
                    root_only=folder_id is None,
                )
                paths = _path_by_id(await _folder_index(db))
        except Exception as exc:  # noqa: BLE001
            return _service_error(exc)

        items = result["items"]
        return {
            "status": "ok",
            "folder_id": folder_id,
            "folder_path": paths.get(folder_id, "/") if folder_id else "/",
            "files": [_file_row(r) for r in items],
            "count": len(items),
            "total_in_folder": result["total"],
            **(
                {"note": f"Showing {len(items)} of {result['total']} files in this folder."}
                if result["total"] > len(items) else {}
            ),
        }

    # ------------------------------------------------------------------ read

    async def read_org_file(file_id: str) -> Dict[str, Any]:
        """Read the text content of ONE file from the organization's file storage.

        Get a file_id from find_org_files or list_org_folder_files first — never guess one.
        Long files are truncated; binary files (PDF, images, audio, video, Office documents)
        are NOT returned as text, you get a short note describing them instead.

        This reads the user's durable organization files, NOT your own scratchpad workspace.

        Args:
            file_id: id of the file, from find_org_files or list_org_folder_files.
        """
        from app.services.storage.file_service import FileService

        try:
            parsed = uuid.UUID(str(file_id).strip())
        except (ValueError, AttributeError, TypeError):
            return {"status": "error",
                    "error": "file_id must be an id returned by find_org_files."}

        try:
            async with db_session_maker() as db:
                service = FileService(db)
                meta = await service.get_file(
                    organization_id=organization_id, file_id=parsed
                )
                if _is_binary(meta["content_type"]):
                    # Refused BEFORE the download: there is nothing useful to read, so buffering
                    # megabytes to hand back replacement characters would be pure waste.
                    return {
                        "status": "not_text",
                        "file_id": meta["id"],
                        "name": meta["original_name"],
                        "type": meta["content_type"],
                        "size_bytes": meta["size"],
                        "message": (
                            f"'{meta['original_name']}' is a binary "
                            f"{meta['content_type']} file ({meta['size']} bytes); its content "
                            f"cannot be shown as text."
                        ),
                    }
                # lossy=True: a read-only caller is better served by a best-effort string than by
                # an error. The strict decode is reserved for append, where the decoded text gets
                # written back and a replacement character would be persisted.
                text = await service.read_text_content(
                    organization_id=organization_id, file_id=parsed, lossy=True
                )
        except Exception as exc:  # noqa: BLE001
            return _service_error(exc)

        # Second line of defence. `content_type` is whatever the uploader declared, so a PDF sent
        # as text/plain sails past the check above; the decoded bytes are the evidence. Measured on
        # the truncated window, so the cost does not scale with the file.
        window = text[:_MAX_FILE_CHARS]
        if window and (window.count("�") / len(window)) > _MOJIBAKE_REFUSAL_RATIO:
            return {
                "status": "not_text",
                "file_id": meta["id"],
                "name": meta["original_name"],
                "type": meta["content_type"],
                "size_bytes": meta["size"],
                "message": (
                    f"'{meta['original_name']}' is not readable as text — its bytes are binary "
                    f"despite being stored as {meta['content_type']}."
                ),
            }

        truncated = len(text) > _MAX_FILE_CHARS
        return {
            "status": "ok",
            "file_id": meta["id"],
            "name": meta["original_name"],
            "type": meta["content_type"],
            "size_bytes": meta["size"],
            "content": text[:_MAX_FILE_CHARS],
            **(
                {"truncated": True,
                 "note": f"Showing the first {_MAX_FILE_CHARS} of {len(text)} characters."}
                if truncated else {}
            ),
        }

    # ------------------------------------------------------------------ mutations

    async def write_org_file(
        file_name: str,
        content: str,
        folder: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create a NEW file in the organization's file storage from text.

        Use this to save something for the user — a summary, a report, a generated document.
        Creates a new file every time: if the name is already taken the new file is saved as
        "name (1).ext" rather than replacing anything. To add to an existing file, use
        append_org_file instead.

        This ALWAYS pauses for the user's approval first. Do NOT ask for permission in a separate
        message — just call it, and the approval card is shown automatically.

        This writes to the user's durable organization files, NOT your own scratchpad workspace.

        Args:
            file_name: display name for the new file, e.g. "meeting-notes.md".
            content: the full text to write.
            folder: optional destination folder name or folder_id; omit for the top level.
        """
        # Everything up to the interrupt must be side-effect-free AND repeatable: this whole
        # function body runs again when the user answers. Resolving the folder here is a read, so
        # re-running it is harmless, and it lets the approval card name the real destination.
        folder_id: Optional[str] = None
        folder_path = "/"
        if folder:
            try:
                async with db_session_maker() as db:
                    resolved = await _resolve_folder(db, folder)
                    if "folder_id" not in resolved:
                        return resolved
                    folder_id = resolved["folder_id"]
                    folder_path = _path_by_id(await _folder_index(db)).get(folder_id, "/")
            except Exception as exc:  # noqa: BLE001
                return _service_error(exc)

        if _requires_approval("write_org_file", profile):
            approved = await _ask_approval(
                tool_name="write_org_file",
                message=(
                    f"Create **{_safe_label(file_name)}** in `{_safe_label(folder_path)}` "
                    f"({len(content.encode('utf-8'))} bytes) in your organization's files?"
                ),
                # The resolved id goes in the context so the audit record says which folder was
                # approved, not just what the card called it. NOTE: because the whole coroutine
                # re-runs on resume, the folder is resolved again after the answer — if it were
                # renamed in between, the write follows the NAME. Narrow, and unavoidable while
                # the resume payload is a bare yes/no with nowhere to carry the id back.
                context={"file_name": file_name, "folder_path": folder_path,
                         "folder_id": folder_id},
            )
            if not approved:
                return {"status": "cancelled",
                        "reason": "User did not approve creating the file."}

        from app.services.storage.file_service import FileService

        try:
            async with db_session_maker() as db:
                row = await FileService(db).create_text_file(
                    organization_id=organization_id,
                    user_id=author_id,
                    name=file_name,
                    content=content,
                    folder_id=uuid.UUID(folder_id) if folder_id else None,
                )
        except Exception as exc:  # noqa: BLE001
            return _service_error(exc)

        return {
            "status": "ok",
            "file_id": row["id"],
            "name": row["original_name"],
            "size_bytes": row["size"],
            "folder_path": folder_path,
            **(
                {"note": f"A file named '{file_name}' already existed, so this one was saved as "
                         f"'{row['original_name']}'."}
                if row["original_name"] != file_name else {}
            ),
        }

    async def append_org_file(file_id: str, content: str) -> Dict[str, Any]:
        """Add text to the END of an existing file in the organization's file storage.

        Use this for running logs and for extending a document you or the user created earlier.
        The file's existing content is preserved and your text is added after it. Files that are
        not text (PDF, images) cannot be appended to.

        This ALWAYS pauses for the user's approval first. Do NOT ask for permission in a separate
        message — just call it, and the approval card is shown automatically.

        Args:
            file_id: id of the file to extend, from find_org_files or list_org_folder_files.
            content: text to add at the end. Start it with "\\n" if you want a new line.
        """
        try:
            parsed = uuid.UUID(str(file_id).strip())
        except (ValueError, AttributeError, TypeError):
            return {"status": "error",
                    "error": "file_id must be an id returned by find_org_files."}

        from app.services.storage.file_service import FileService

        # A read, so it is safe to repeat when this function re-runs after the interrupt — and it
        # means the approval card can name the file instead of showing the user a bare id.
        try:
            async with db_session_maker() as db:
                meta = await FileService(db).get_file(
                    organization_id=organization_id, file_id=parsed
                )
        except Exception as exc:  # noqa: BLE001
            return _service_error(exc)

        # Routed through the predicate rather than hardcoded, even though it always returns True
        # today: one place decides the policy, so a future change cannot leave the two mutations
        # disagreeing, and the gate tests actually bind to the code that runs.
        if _requires_approval("append_org_file", profile):
            approved = await _ask_approval(
                tool_name="append_org_file",
                message=(
                    f"Add {len(content.encode('utf-8'))} bytes to the end of "
                    f"**{_safe_label(meta['original_name'])}**? "
                    f"This changes a file you already have."
                ),
                context={"file_id": meta["id"], "file_name": meta["original_name"]},
            )
            if not approved:
                return {"status": "cancelled",
                        "reason": "User did not approve changing the file."}

        try:
            async with db_session_maker() as db:
                row = await FileService(db).append_text_content(
                    organization_id=organization_id, file_id=parsed, content=content
                )
        except Exception as exc:  # noqa: BLE001
            return _service_error(exc)

        return {
            "status": "ok",
            "file_id": row["id"],
            "name": row["original_name"],
            "size_bytes": row["size"],
        }

    return [
        find_org_files,
        list_org_folder_files,
        read_org_file,
        write_org_file,
        append_org_file,
    ]
