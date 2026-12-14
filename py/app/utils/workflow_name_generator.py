"""Workflow name + default-schema generation.

Backend mirror of `realtime/src/utils/workflowNameGenerator.ts`. New empty
workflows are normally created by the realtime service (the "+ new workflow" path), which
writes the row directly to the shared `workflows` table. When the backend seeds
a default workflow for a brand-new organization it MUST produce a byte-for-byte
equivalent row so a seeded workflow is indistinguishable from a "+"-created one.

Two things are reproduced here:
  1. generate_workflow_name() — an `adjective-noun-NNN` slug drawn from the same
     vocabulary the realtime service uses (see _workflow_name_words.py), e.g. "elegant-circuit-847".
  2. build_default_workflow_schema() — the FLAT workflow_schema that the realtime service
     stores. Note: the realtime service builds a nested `{workflow: {...}}` object and then
     runs `normalizeSchemaToFlat` before INSERT, which (a) drops the top-level
     `input`/`stream` keys and (b) lifts `config` to the top level. We emit the
     already-flattened result directly.
"""
from __future__ import annotations

import random
from typing import Any, Dict, List, Optional

from ._workflow_name_words import ADJECTIVES, WORKFLOW_NOUNS

# the realtime service: NumberDictionary.generate({ min: 100, max: 999 })
_NUMBER_MIN = 100
_NUMBER_MAX = 999


def generate_workflow_name() -> str:
    """Generate a unique-ish workflow name like "elegant-circuit-847".

    Mirrors the realtime service `generateWorkflowName()`: one word from each of
    [adjectives, workflow-nouns, 3-digit-number], joined by '-', lower-cased.
    The word lists are already lower-case; `.lower()` is belt-and-suspenders.
    """
    adjective = random.choice(ADJECTIVES)
    noun = random.choice(WORKFLOW_NOUNS)
    number = random.randint(_NUMBER_MIN, _NUMBER_MAX)
    return f"{adjective}-{noun}-{number}".lower()


def build_default_workflow_schema(
    name: str,
    author_email: Optional[str] = None,
    description: str = "",
    tags: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Build the FLAT workflow_schema for an empty workflow (only a start node).

    Equivalent to the realtime service `generateDefaultWorkflowSchema(...)` AFTER
    `normalizeSchemaToFlat`. `__start__`/`__end__` are virtual nodes and are
    intentionally absent from `nodes`, so an empty workflow is `nodes: [], edges: []`.
    """
    return {
        "metadata": {
            "name": name,
            "description": description or "",
            "version": "1.0.0",
            "tags": tags or [],
            "author": author_email,
        },
        # Top-level config lifted by normalizeSchemaToFlat from the WS payload's
        # `config: { thread_id: null }`. Kept identical for parity.
        "config": {"thread_id": None},
        "state_schema": {"fields": {}},
        "nodes": [],
        "edges": [],
        "entry_point": "__start__",
    }
