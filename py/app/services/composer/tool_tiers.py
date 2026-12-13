"""Two-tier tool binding for the composer.

A turn opens in **INSPECT**: read, discovery and question tools only. The agent calls
``enter_build_mode`` when it is ready to author, which binds the mutation tools for the rest of the
turn.

Two reasons, and the second is the one that is easy to miss:

1. **Cost.** Measured on production, the median build turn makes 2 tool calls before its first
   authoring call and ~24% of a build turn's calls precede any authoring — and every one of those
   calls carries the full bound context. Read-only turns carry it for nothing at all.
2. **Behaviour.** An agent holding twelve authoring tools looks for something to author. Withholding
   them is not only cheaper, it stops a question from turning into an edit.

The failure mode is chosen deliberately: **build mode is the ABSENCE of narrowing.** If the tier
logic breaks, every tool is bound and the agent behaves exactly like v1 — degraded to today, never
to a builder that cannot build.
"""
from __future__ import annotations

import logging
from typing import Any, Callable, Iterable, List, Optional, Set

from langchain.agents.middleware.types import AgentMiddleware

logger = logging.getLogger(__name__)

# Signal the agent emits to leave INSPECT. Kept as a constant because the middleware, the tool and
# the prompt all have to agree on it, and a typo in any of them would silently strand the agent in
# INSPECT with no way to author.
ENTER_BUILD_MODE = "enter_build_mode"


class TierMiddleware(AgentMiddleware):
    """Withhold the authoring tools until the agent asks for them.

    Tier state is derived from the message history rather than stored: a turn is in AUTHOR mode
    once ``enter_build_mode`` appears among its tool calls. Deriving it means a resumed run — after
    a human-in-the-loop interrupt, for instance — recovers the right tier from the transcript
    instead of depending on state that the resume path would have to remember to carry.
    """

    def __init__(self, authoring_tool_names: Iterable[str]) -> None:
        super().__init__()
        self._authoring: Set[str] = set(authoring_tool_names)

    def _in_build_mode(self, request: Any) -> bool:
        for message in reversed(getattr(request, "messages", []) or []):
            for call in getattr(message, "tool_calls", None) or []:
                name = call.get("name") if isinstance(call, dict) else getattr(call, "name", None)
                if name == ENTER_BUILD_MODE:
                    return True
        return False

    def _apply(self, request: Any) -> Any:
        try:
            if self._in_build_mode(request):
                return request
            tools = [t for t in request.tools if _tool_name(t) not in self._authoring]
            return request.override(tools=tools)
        except Exception:  # pragma: no cover — never break a model call over tier selection
            # Falling through leaves every tool bound, which is v1's behaviour. That is the whole
            # point of making build mode the absence of narrowing.
            logger.warning("Tier selection failed; leaving the full toolset bound", exc_info=True)
            return request

    def wrap_model_call(self, request, handler):
        return handler(self._apply(request))

    async def awrap_model_call(self, request, handler):
        return await handler(self._apply(request))


def _tool_name(tool: Any) -> Optional[str]:
    return getattr(tool, "name", None) or getattr(tool, "__name__", None)


async def enter_build_mode(reason: str) -> dict:
    """Switch from inspecting to authoring. Call this once you know what to build or change.

    Until you call it you can read the workflow, look up integrations and credentials, run
    integration tools and ask the user questions — but you cannot modify the workflow. Calling it
    binds the authoring tools for the rest of this turn.

    Args:
        reason: one short sentence on what you are about to build or change.
    """
    return {"mode": "build", "reason": reason}
