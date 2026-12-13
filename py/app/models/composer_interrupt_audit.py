"""Composer Interrupt Audit ORM model.

One row per interrupt(question) instance. Lifecycle:
- pending: written when interrupt() fires
- resumed: updated when user answers and agent resumes successfully
- expired: written by GC cron when TTL exceeded (Phase 6)
- cancelled: written when chat is cancelled while waiting (Phase 6)
- failed: written when resume errors out (Phase 6)

Master plan: MODULEX_COMPOSER_INTERRUPT_PLAN.md section 10.4.
Phase 5c verdict: unchanged (briefing §11.5.18) — upstream provides
lifecycle-callback instrumentation seam, not a replacement for the
queryable Postgres audit row.
"""
import uuid

from sqlalchemy import (
    Column, String, DateTime, ForeignKey, Index, Integer, text,
)
from sqlalchemy.dialects.postgresql import UUID, JSONB

from ..core.database import Base


class ComposerInterruptAudit(Base):
    __tablename__ = "composer_interrupt_audit"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    # ── Chain back to the chat / run ──────────────────────────────────
    # Note: single-column indexes (composer_chat_id, run_id, request_id,
    # integration_name, created_at) are created by the migration script
    # `py/migrations/schema/add_composer_interrupt_audit.py` with explicit
    # `idx_composer_audit_*` names. The `unique=True` on request_id still
    # creates the unique constraint (and its implicit unique index) here.
    composer_chat_id = Column(
        UUID(as_uuid=True),
        ForeignKey("composer_chats.id", ondelete="CASCADE"),
        nullable=False,
    )
    run_id = Column(String(36), nullable=False)
    request_id = Column(String(64), nullable=False, unique=True)

    # ── Who triggered / answered ──────────────────────────────────────
    triggered_by_user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    answered_by_user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    # ── Question content ──────────────────────────────────────────────
    kind = Column(String(50), nullable=False)
    question_payload = Column(JSONB, nullable=False)
    response_payload = Column(JSONB, nullable=True)

    # ── Optional cross-refs ──────────────────────────────────────────
    target_workflow_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workflows.id", ondelete="SET NULL"),
        nullable=True,
    )
    integration_name = Column(String(100), nullable=True)

    # ── Outcome lifecycle ─────────────────────────────────────────────
    outcome = Column(String(20), nullable=False)  # pending | resumed | expired | cancelled | failed

    # ── Timestamps ────────────────────────────────────────────────────
    created_at = Column(
        DateTime(timezone=True),
        server_default=text("CURRENT_TIMESTAMP"),
        nullable=False,
    )
    resolved_at = Column(DateTime(timezone=True), nullable=True)
    latency_ms = Column(Integer, nullable=True)

    __table_args__ = (
        Index(
            "idx_composer_audit_chat_outcome",
            "composer_chat_id", "outcome",
        ),
        Index(
            "idx_composer_audit_pending",
            "outcome",
            postgresql_where=text("outcome = 'pending'"),
        ),
        {"comment": "One row per composer HITL interrupt instance"},
    )

    def __repr__(self) -> str:
        return (
            f"<ComposerInterruptAudit(request_id={self.request_id!r}, "
            f"kind={self.kind!r}, outcome={self.outcome!r})>"
        )
