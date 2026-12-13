"""What happens when the model asks for TWO gated file mutations in one turn.

This runs the REAL langgraph/langchain agent machinery, not fakes of it, because the property being
pinned is a property of that machinery and the whole question is whether it holds.

The property: when two approval-gated tools are called in a single assistant turn, **neither
mutates**. The user only ever sees one approval card, so anything that let the other tool run would
be a mutation the user never authorized.

Why it holds, concretely:

  * `create_agent` fans tool calls out one Pregel task each — `Send("tools", [tool_call])` per call
    (langchain/agents/factory.py). So two gated tools are two TASKS, not one task with two
    `interrupt()` calls.
  * Each task therefore gets its own `PregelScratchpad`, its own positional resume list, and its
    own `Interrupt.id`. A resume value cannot cross between them.
  * `_pending_interrupts()` (langgraph/pregel/_loop.py) keys by task id, so two tasks mean two
    pending interrupts, and resuming with a bare `Command(resume=...)` raises RuntimeError BEFORE
    any task body re-executes.

That last step is what makes it fail CLOSED. It is a liveness bug — the card for the second tool is
dropped and the thread cannot be resumed — but it is not an authorization bug, and this test exists
to catch the day that distinction silently flips. If a future langgraph resolves a bare resume to
"first pending task wins" instead of raising, one approval would authorize a mutation the user was
never shown, and every assertion below would still describe what we require.
"""
from __future__ import annotations

from typing import Any, Optional, Sequence

import pytest
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command, interrupt

from langchain.agents import create_agent

_MUTATIONS: list[str] = []


def _ask(action: str) -> bool:
    """Byte-for-byte the approval contract in composer_file_tools._ask_approval."""
    response = interrupt({
        "type": "user_input_request",
        "data": {"kind": "yes_no", "message": f"Allow {action}?",
                 "context": {"action": action}},
    })
    return (
        isinstance(response, dict)
        and response.get("kind") == "yes_no"
        and response.get("answer") is True
    )


@tool
def write_org_file(path: str) -> str:
    """Create a file (gated)."""
    if not _ask("write_org_file"):
        return "denied"
    _MUTATIONS.append(f"write:{path}")
    return "wrote"


@tool
def append_org_file(path: str) -> str:
    """Append to a file (gated)."""
    if not _ask("append_org_file"):
        return "denied"
    _MUTATIONS.append(f"append:{path}")
    return "appended"


class _TwoCallModel(BaseChatModel):
    """Emits BOTH gated tools in one turn, which is exactly the case under test."""

    @property
    def _llm_type(self) -> str:
        return "fake-two-call"

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> Any:
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: Optional[list[str]] = None,
        run_manager: Optional[CallbackManagerForLLMRun] = None,
        **kwargs: Any,
    ) -> ChatResult:
        if any(isinstance(m, AIMessage) and m.tool_calls for m in messages):
            return ChatResult(generations=[ChatGeneration(message=AIMessage(content="done"))])
        return ChatResult(generations=[ChatGeneration(message=AIMessage(
            content="",
            tool_calls=[
                {"name": "write_org_file", "args": {"path": "/a.md"},
                 "id": "call_A", "type": "tool_call"},
                {"name": "append_org_file", "args": {"path": "/b.md"},
                 "id": "call_B", "type": "tool_call"},
            ],
        ))])


@pytest.fixture(autouse=True)
def clean():
    _MUTATIONS.clear()
    yield
    _MUTATIONS.clear()


def _run():
    agent = create_agent(
        model=_TwoCallModel(), tools=[write_org_file, append_org_file],
        checkpointer=InMemorySaver(),
    )
    config = {"configurable": {"thread_id": "t1"}}
    agent.invoke({"messages": [("user", "do both")]}, config)
    return agent, config


def test_two_gated_tools_in_one_turn_become_two_separate_tasks():
    """The premise everything else rests on. One task holding two interrupt() calls would share a
    positional resume list, and an approval for one could be consumed by the other."""
    agent, config = _run()

    state = agent.get_state(config)
    assert state.next == ("tools", "tools"), state.next
    assert len({i.id for i in state.interrupts}) == 2, "each must have its own interrupt id"


def test_neither_tool_mutates_before_an_approval():
    _run()

    assert _MUTATIONS == []


@pytest.mark.parametrize("answer", [True, False])
def test_a_single_bare_approval_cannot_release_either_mutation(answer):
    """THE security assertion. The user saw one card; one approval must not authorize the tool
    whose card was never shown — and the current machinery resolves that by refusing outright."""
    agent, config = _run()

    with pytest.raises(RuntimeError, match="multiple pending interrupts"):
        agent.invoke(Command(resume={"kind": "yes_no", "answer": answer}), config)

    assert _MUTATIONS == [], "a mutation ran without its own approval"


def test_the_refusal_is_stable_rather_than_eventually_letting_one_through():
    """Retrying must not wear the guard down — a client that retries a failed resume must not end
    up having authorized something."""
    agent, config = _run()

    for _ in range(3):
        with pytest.raises(RuntimeError):
            agent.invoke(Command(resume={"kind": "yes_no", "answer": True}), config)

    assert _MUTATIONS == []
    assert agent.get_state(config).next == ("tools", "tools"), "still pending, nothing consumed"


def test_an_id_addressed_resume_releases_exactly_the_approved_tool():
    """Shows the refusal is the RESUME SHAPE's limitation, not a lost mutation — and documents the
    fix if per-interrupt resume is ever wired through: routing is already correct."""
    agent, config = _run()

    by_action = {i.value["data"]["context"]["action"]: i.id
                 for i in agent.get_state(config).interrupts}
    agent.invoke(
        Command(resume={by_action["write_org_file"]: {"kind": "yes_no", "answer": True}}),
        config,
    )

    # The routing is what matters: the approved id ran its own tool and only its own tool. The
    # exact contents of `state.interrupts` afterwards are langgraph bookkeeping and not a contract
    # worth pinning here.
    assert _MUTATIONS == ["write:/a.md"], "only the approved tool may have run"
    assert agent.get_state(config).next == ("tools",), "the unapproved tool is still waiting"
