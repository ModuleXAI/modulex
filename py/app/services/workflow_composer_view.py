"""The model-facing projection of a workflow, and access to the text it hides.

Architecture v2 phase 3. The composer currently reads the raw stored document: canvas coordinates,
retry defaults, static output declarations, every optional field, and every prompt in full.
Measured on production, that is ~3,030 tokens for an average workflow and **15,014 for the largest
real one** — and a tool result stays in the model's context for the rest of the turn, so one read
is re-sent on every later model call in that turn.

Two mechanisms, and the first matters more than the second:

1. **The outline is the default.** `build_outline` gives id, type, name and connections only —
   about 25 tokens a node. A model that starts there asks for three nodes' configs, not thirty,
   so the aggregate problem mostly disappears before virtualization does anything.
2. **Large text becomes a reference.** Any config string over the threshold is replaced by a
   handle carrying its hash, size and first line. The model can read it, search it, patch it — or
   leave it alone, which is the case that matters: **preserving an untouched field costs nothing,
   because it is never materialised.**

Threshold set from measurement, not preference
----------------------------------------------
Every config string field in production, bucketed:

    <120      47 fields   1,851 chars    1.8%
    120-240   74 fields  14,021 chars   13.3%
    240-500   97 fields  33,641 chars   32.0%   <- the largest single bucket
    500-1k    29 fields  19,496 chars   18.6%
    1k-2k     20 fields  25,258 chars   24.0%
    >2k        4 fields  10,805 chars   10.3%

A reference costs roughly `preview + 70` characters of envelope, so virtualizing is only worth it
while the reference is comfortably smaller than the content. At 250 characters with an 80-character
preview the reference is ~150 chars — a 40% saving at the threshold itself, 79% at the mean
`system_prompt` (711), 94% at the largest field today (2,403), and 99.7% at the 50,000-token prompt
this is designed for. It captures **84.9%** of all config text; a 1,200-character threshold would
have captured 34%.
"""
from __future__ import annotations

import hashlib
import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

# Below this, a reference costs about as much as the content it replaces.
TEXT_THRESHOLD = 250

# Enough to identify a field's purpose — prompts almost always open with a role statement.
PREVIEW_MAX = 80

# Past this many references in one response, previews shorten: identification survives, bulk does
# not. Dozens of medium fields are the case a per-field rule alone does not cover.
PREVIEW_COMPRESSION_AFTER = 25
PREVIEW_COMPRESSED = 40

TEXT_REF_KEY = "$text"


def text_digest(value: str) -> str:
    return "sha256:" + hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


def _preview(value: str, limit: int) -> str:
    """First line, trimmed to `limit`. The first line carries the most identifying signal."""
    first = value.lstrip().split("\n", 1)[0].strip()
    if len(first) <= limit:
        return first
    return first[: limit - 1].rstrip() + "…"


def make_text_ref(value: str, preview_limit: int = PREVIEW_MAX) -> Dict[str, Any]:
    """The handle that replaces a large string in the composer's view.

    The hash is not decoration: it lets the server verify that a write which intended to preserve
    a field actually did, and lets the model tell whether two nodes share a prompt without reading
    either.
    """
    return {
        TEXT_REF_KEY: text_digest(value),
        "chars": len(value),
        "lines": value.count("\n") + 1,
        "preview": _preview(value, preview_limit),
    }


def is_text_ref(value: Any) -> bool:
    return isinstance(value, dict) and TEXT_REF_KEY in value


def virtualize(value: Any, preview_limit: int = PREVIEW_MAX) -> Any:
    """Replace one value with a reference if it is a string over the threshold."""
    if isinstance(value, str) and len(value) > TEXT_THRESHOLD:
        return make_text_ref(value, preview_limit)
    return value


def virtualize_config(
    config: Dict[str, Any], preview_limit: int = PREVIEW_MAX
) -> Tuple[Dict[str, Any], int]:
    """Virtualize every oversized string in a config, at any depth.

    Returns `(config, reference_count)`. Nested because prompts are not always top-level — an
    agent's messages list and a transformer's operations both nest them.
    """
    count = 0

    def walk(node: Any) -> Any:
        nonlocal count
        if isinstance(node, str):
            out = virtualize(node, preview_limit)
            if out is not node:
                count += 1
            return out
        if isinstance(node, dict):
            return {k: walk(v) for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v) for v in node]
        return node

    return walk(config), count


# --------------------------------------------------------------------------------------
# The view
# --------------------------------------------------------------------------------------

def _connections(node_id: str, edges: Iterable[Dict[str, Any]]) -> Any:
    """Outgoing edges, grouped under their source node.

    A single unnamed target collapses to a bare string — the overwhelmingly common case, and
    wrapping it in an object would cost tokens to say nothing. Named ports stay keyed so a routing
    node reads as what it is.
    """
    outgoing = [e for e in edges if e.get("source_node_id") == node_id]
    if not outgoing:
        return None
    if len(outgoing) == 1 and outgoing[0].get("source_port") == "out":
        return outgoing[0]["target_node_id"]
    grouped: Dict[str, Any] = {}
    for edge in outgoing:
        port = edge.get("source_port") or "out"
        target = edge["target_node_id"]
        if port in grouped:
            existing = grouped[port]
            grouped[port] = existing + [target] if isinstance(existing, list) else [existing, target]
        else:
            grouped[port] = target
    return grouped


def build_outline(
    nodes: List[Dict[str, Any]], edges: List[Dict[str, Any]]
) -> Dict[str, Any]:
    """The cheapest useful representation: what exists and how it is wired.

    No configs at all. This is meant to be the model's FIRST read of any workflow, so that asking
    for configs becomes a deliberate, narrow act.
    """
    out: Dict[str, Any] = {}
    for node in nodes:
        entry: Dict[str, Any] = {"type": node.get("type")}
        if node.get("name"):
            entry["name"] = node["name"]
        connects = _connections(node["id"], edges)
        if connects is not None:
            entry["connects_to"] = connects
        # Membership is topology, not decoration: without it a loop body reads as four unrelated
        # nodes and the model cannot tell what iterates. It costs one short key on the few nodes
        # that have it, which is why it earns a place in the cheapest view.
        if node.get("parent_id"):
            entry["inside"] = node["parent_id"]
        if (node.get("type") or "") == "note":
            # A note is the reason to read a workflow before rearranging it — "don't touch this
            # branch, a customer depends on it" exists nowhere else. So it belongs in the always-read
            # view, not behind a second call.
            #
            # It is also the only free prose in that view, and anyone who can write workflow_schema
            # can put it there — including the collaborative layer, which does not validate. The
            # composer holds credential and tool-execution tools, so this is labelled as authored
            # content rather than emitted as a bare field alongside structural facts, and truncated
            # like every other large value.
            text = str((node.get("config") or {}).get("text") or "")
            if text:
                entry["annotation"] = {"author_text": _preview(text, PREVIEW_MAX)}
        if node.get("enabled") is False:
            entry["enabled"] = False
        out[node["id"]] = entry
    return {"nodes": out}


def build_node_view(
    node: Dict[str, Any],
    edges: List[Dict[str, Any]],
    preview_limit: int = PREVIEW_MAX,
) -> Tuple[Dict[str, Any], int]:
    """One node as the model should see it.

    Dropped: position, port orientation, render height, and `enabled` when true — geometry never
    informs a decision the composer makes, and a default carries no information.

    `parent_id` is kept, because it is the opposite of geometry: it decides what runs repeatedly.
    """
    config, refs = virtualize_config(node.get("config") or {}, preview_limit)
    view: Dict[str, Any] = {"id": node["id"], "type": node.get("type")}
    if node.get("parent_id"):
        view["inside"] = node["parent_id"]
    if node.get("name"):
        view["name"] = node["name"]
    if node.get("description"):
        view["description"] = node["description"]
    if node.get("enabled") is False:
        view["enabled"] = False
    if config:
        view["config"] = config
    connects = _connections(node["id"], edges)
    if connects is not None:
        view["connects_to"] = connects
    return view, refs


def build_composer_view(
    nodes: List[Dict[str, Any]],
    edges: List[Dict[str, Any]],
    node_ids: Optional[Iterable[str]] = None,
) -> Dict[str, Any]:
    """Full views for the requested nodes (or all of them).

    Preview length adapts to how many references the response carries: past
    `PREVIEW_COMPRESSION_AFTER` they shorten, so a request spanning many prompt-heavy nodes
    degrades gracefully instead of quietly becoming the thing this module exists to prevent.
    """
    wanted = set(node_ids) if node_ids is not None else None
    selected = [n for n in nodes if wanted is None or n["id"] in wanted]

    # Two passes: the first only counts, so the preview length is decided before anything is built.
    total_refs = sum(virtualize_config(n.get("config") or {})[1] for n in selected)
    limit = PREVIEW_COMPRESSED if total_refs > PREVIEW_COMPRESSION_AFTER else PREVIEW_MAX

    views = []
    for node in selected:
        view, _ = build_node_view(node, edges, limit)
        views.append(view)

    result: Dict[str, Any] = {"nodes": views}
    if wanted is not None:
        missing = sorted(wanted - {n["id"] for n in selected})
        if missing:
            result["not_found"] = missing
    return result


# --------------------------------------------------------------------------------------
# Reaching the text a reference stands for
# --------------------------------------------------------------------------------------

def resolve_field(config: Dict[str, Any], field_path: str) -> Optional[str]:
    """Follow a dotted path into a config and return the string there, if any."""
    current: Any = config
    for part in field_path.split("."):
        if isinstance(current, list):
            try:
                current = current[int(part)]
                continue
            except (ValueError, IndexError):
                return None
        if not isinstance(current, dict) or part not in current:
            return None
        current = current[part]
    return current if isinstance(current, str) else None


def read_text(
    config: Dict[str, Any],
    field_path: str,
    offset: Optional[int] = None,
    limit: Optional[int] = None,
) -> Dict[str, Any]:
    """Read a field's text, optionally a line window of it.

    `offset` is 1-based to match how every editor and every error message counts lines; a model
    that has just been told "line 412" should be able to use that number directly.
    """
    value = resolve_field(config, field_path)
    if value is None:
        return {"error": f"No text field at {field_path!r}."}
    lines = value.split("\n")
    if offset is None and limit is None:
        return {"field": field_path, "chars": len(value), "lines": len(lines), "text": value}
    start = max(0, (offset or 1) - 1)
    end = len(lines) if limit is None else start + limit
    window = lines[start:end]
    return {
        "field": field_path,
        "chars": len(value),
        "lines": len(lines),
        "offset": start + 1,
        "returned_lines": len(window),
        "text": "\n".join(window),
    }


def search_text(
    config: Dict[str, Any], field_path: str, pattern: str, max_matches: int = 20
) -> Dict[str, Any]:
    """Find `pattern` in a field and return matching lines with their numbers.

    Returns matching LINES rather than offsets so a result can be fed straight back into
    `read_text(offset=...)` — discovery and retrieval share one coordinate system.
    """
    value = resolve_field(config, field_path)
    if value is None:
        return {"error": f"No text field at {field_path!r}."}
    try:
        rx = re.compile(pattern)
    except re.error as exc:
        return {"error": f"Invalid pattern: {exc}"}
    matches = []
    for number, line in enumerate(value.split("\n"), start=1):
        if rx.search(line):
            matches.append({"line": number, "text": line[:300]})
            if len(matches) >= max_matches:
                break
    return {"field": field_path, "matches": matches, "truncated": len(matches) >= max_matches}


def patch_text(
    config: Dict[str, Any], field_path: str, old: str, new: str
) -> Dict[str, Any]:
    """Replace an exact substring inside a field, without moving the rest through the model.

    Exact and unique on purpose. A non-unique `old` is refused rather than replaced first-wins:
    the model cannot see the whole field, so it cannot know which occurrence it would have hit,
    and a silent wrong edit inside an unread 50,000-token prompt is close to undetectable.
    """
    value = resolve_field(config, field_path)
    if value is None:
        return {"error": f"No text field at {field_path!r}."}
    occurrences = value.count(old)
    if occurrences == 0:
        return {"error": "Text to replace was not found in this field."}
    if occurrences > 1:
        return {
            "error": (
                f"Text to replace appears {occurrences} times; include enough surrounding "
                f"context to make it unique."
            )
        }
    return {
        "field": field_path,
        "text": value.replace(old, new, 1),
        "chars_before": len(value),
        "chars_after": len(value) - len(old) + len(new),
    }
