"""Tests for ComposerInterruptAudit ORM model."""
import uuid

from app.models.composer_interrupt_audit import ComposerInterruptAudit


class TestComposerInterruptAuditModel:
    def test_construct_minimal(self):
        row = ComposerInterruptAudit(
            composer_chat_id=uuid.uuid4(),
            run_id="run-1",
            request_id="req-1",
            kind="single_choice",
            question_payload={"kind": "single_choice", "options": []},
            outcome="pending",
        )
        assert row.outcome == "pending"
        assert row.response_payload is None
        assert row.latency_ms is None

    def test_repr(self):
        row = ComposerInterruptAudit(
            composer_chat_id=uuid.uuid4(),
            run_id="r",
            request_id="req-abc",
            kind="yes_no",
            question_payload={},
            outcome="pending",
        )
        assert "req-abc" in repr(row)
        assert "yes_no" in repr(row)
