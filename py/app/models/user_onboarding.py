"""Persistent first-run onboarding state — one row per user.

The frontend shows its cinematic first-run onboarding overture only to
genuinely eligible new users, and must decide that BEFORE the app shell paints
(otherwise the app flashes for a beat before onboarding starts). That decision
needs a server-owned source of truth, delivered in the initial authenticated
bootstrap (`GET /auth/me`) — not a separate client fetch. This table is that
source of truth.

Scope is PER-USER (keyed on ``users.id``, the internal UUID that
``AuthResult.user_id`` already carries), not per-org: onboarding is a person's
first-run product experience, and a per-user key is the only one that (a) has
the right cardinality — once per human, not once per org they own — and (b)
covers invited users, who never trigger the org-defaults seeding path.

Lifecycle:
  not_started → in_progress → (completed | skipped)
``completed`` and ``skipped`` are TERMINAL. ``completed`` is the strongest
terminal state and is never downgraded — a later stale ``skipped`` / progress
update must not un-complete a finished record (see OnboardingService).

Eligibility (``should_show``) is intentionally STATUS-based only:
``should_show = status in ('not_started', 'in_progress')``. ``version`` is
stored (which onboarding campaign the row belongs to) but not gated on yet, so
re-onboarding on a future version bump stays a deliberate, separate decision.

Population:
  - New users: seeded ``not_started`` at JIT provisioning
    (``AuthService.ensure_user_provisioned``), idempotently + savepoint-isolated.
  - Pre-existing users at rollout: grandfathered ``completed`` by the backfill
    in ``migrations/schema/add_user_onboarding.py`` so they never see first-run
    onboarding (an absent record is likewise treated as already-onboarded).
"""
from sqlalchemy import (
    Column, String, DateTime, Boolean, Text, ForeignKey,
    CheckConstraint, text,
)
from sqlalchemy.dialects.postgresql import UUID
import uuid

from ..core.database import Base


class UserOnboardingState(Base):
    """Server-owned, per-user first-run onboarding state."""

    __tablename__ = "user_onboarding_states"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        # BOTH defaults on purpose: server_default so create_all emits
        # `DEFAULT gen_random_uuid()` (which the raw-SQL grandfather backfill
        # relies on when it omits id), and the client-side default so ORM
        # inserts still work identically. Without the server_default the table
        # create_all builds has no id default and the backfill NOT-NULL-fails.
        server_default=text("gen_random_uuid()"),
        default=uuid.uuid4,
    )

    # 1:1 with users. unique=True creates the lookup index (every read is a
    # point lookup by user_id) and is the ON CONFLICT target for the idempotent
    # seed. CASCADE so the record dies with the user.
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )

    # not_started | in_progress | completed | skipped  (see CheckConstraint).
    status = Column(String(20), nullable=False, default="not_started")

    # Which onboarding campaign this row belongs to (e.g. '2026-07-first-run';
    # 'grandfathered' for the rollout backfill). Stored, not gated on.
    version = Column(String(64), nullable=True)

    # FE-owned step continuity + captured answers (all nullable — persisted only
    # if/when the FE PATCHes progress; the FE may also keep these local).
    step = Column(String(64), nullable=True)
    segment = Column(String(64), nullable=True)
    starter_slug = Column(String(128), nullable=True)
    starter_text = Column(Text, nullable=True)
    overture_seen = Column(Boolean, nullable=False, server_default=text("false"))

    # Lifecycle timestamps — stamped once on the first transition into each state.
    started_at = Column(DateTime(timezone=True), nullable=True)     # → in_progress
    completed_at = Column(DateTime(timezone=True), nullable=True)   # → completed
    skipped_at = Column(DateTime(timezone=True), nullable=True)     # → skipped

    created_at = Column(
        DateTime(timezone=True),
        server_default=text("CURRENT_TIMESTAMP"),
        nullable=False,
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=text("CURRENT_TIMESTAMP"),
        onupdate=text("CURRENT_TIMESTAMP"),
        nullable=False,
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('not_started','in_progress','completed','skipped')",
            name="check_user_onboarding_status",
        ),
        {"comment": "Per-user first-run onboarding state (source of truth for "
                    "the FE first-run overture eligibility)."},
    )

    def __repr__(self) -> str:
        return (
            f"<UserOnboardingState(user_id={self.user_id!r}, "
            f"status={self.status!r}, version={self.version!r})>"
        )
