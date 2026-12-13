"""Per-user first-run onboarding state.

Owns the read + mutation logic behind the `/onboarding` router and the
`onboarding` object embedded in `GET /auth/me`. Keyed on ``users.id``
(``AuthResult.user_id``). See ``app/models/user_onboarding.py`` for the
lifecycle + scoping rationale.

The write methods open their own ``AsyncSessionLocal`` (the canonical service
pattern). ``seed_for_user`` is the exception: it writes into the CALLER's
transaction (the JIT-provisioning seam) and never commits — the caller does.
"""
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Union

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.database import AsyncSessionLocal
from ..models.user_onboarding import UserOnboardingState

logger = logging.getLogger(__name__)

# The onboarding "campaign" the FE currently ships. Seeded rows carry this so a
# future version bump can (later) decide whether to re-onboard. `should_show` is
# status-based only for now — version is stored, not gated.
CURRENT_ONBOARDING_VERSION = "2026-07-first-run"

STATUS_NOT_STARTED = "not_started"
STATUS_IN_PROGRESS = "in_progress"
STATUS_COMPLETED = "completed"
STATUS_SKIPPED = "skipped"

# Terminal states — never downgraded by a later skip/progress update.
_TERMINAL_STATUSES = frozenset({STATUS_COMPLETED, STATUS_SKIPPED})
# States for which the FE should still show the first-run overture.
_ACTIVE_STATUSES = frozenset({STATUS_NOT_STARTED, STATUS_IN_PROGRESS})


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _uid(user_id: Union[str, uuid.UUID]) -> uuid.UUID:
    """Coerce AuthResult.user_id (a str) to a UUID for the native-UUID column."""
    return user_id if isinstance(user_id, uuid.UUID) else uuid.UUID(str(user_id))


def _should_show(status: Optional[str]) -> bool:
    """`should_show` is true iff onboarding is not yet terminal."""
    return status in _ACTIVE_STATUSES


class OnboardingService:
    """User-scoped first-run onboarding state machine."""

    # ------------------------------------------------------------------ seed
    @staticmethod
    async def seed_for_user(
        db: AsyncSession,
        *,
        user_id: str,
        version: str = CURRENT_ONBOARDING_VERSION,
    ) -> None:
        """Queue a first-run onboarding row for a brand-new user into the
        CALLER's transaction (no commit here).

        Idempotent: ``ON CONFLICT (user_id) DO NOTHING`` so a returning user, a
        grandfathered user, or a JIT race keeps whatever row already exists —
        this only ever creates the initial ``not_started`` row for a genuinely
        first-seen user. Mirrors the race-safe ``users.has_ever_subscribed``
        upsert idiom.
        """
        stmt = (
            pg_insert(UserOnboardingState)
            .values(
                user_id=_uid(user_id),
                status=STATUS_NOT_STARTED,
                version=version,
                overture_seen=False,
            )
            .on_conflict_do_nothing(index_elements=["user_id"])
        )
        await db.execute(stmt)

    # ------------------------------------------------------------------ read
    @staticmethod
    async def get_bootstrap(user_id: str) -> Dict[str, Any]:
        """Return the `onboarding` object for `GET /auth/me` + `GET /onboarding/state`.

        Fail-OPEN: any error resolves to ``should_show: False``. Onboarding
        eligibility must never be able to break login / bootstrap.
        """
        try:
            async with AsyncSessionLocal() as db:
                row = await OnboardingService._get_row(db, user_id)
                return OnboardingService._to_bootstrap(row)
        except Exception as exc:
            logger.warning(
                f"[onboarding] bootstrap read failed for user {user_id}: {exc}"
            )
            return OnboardingService._empty_bootstrap()

    # ----------------------------------------------------------------- finish
    @staticmethod
    async def finish(
        user_id: str,
        *,
        outcome: str,
        version: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Terminally mark onboarding ``completed`` or ``skipped``.

        Idempotent and terminal-safe:
          - ``completed`` is the strongest terminal state; once set it is never
            downgraded (a later stale ``skipped`` is a no-op).
          - Re-``finish``ing with the same outcome preserves the original
            terminal timestamp.
        """
        if outcome not in _TERMINAL_STATUSES:
            raise ValueError(f"invalid finish outcome: {outcome!r}")

        async with AsyncSessionLocal() as db:
            try:
                row = await OnboardingService._get_row(db, user_id, for_update=True)
                now = _now()

                if row is None:
                    # Defensive: a user finishing onboarding without a seeded row
                    # still gets a durable terminal record.
                    row = UserOnboardingState(
                        user_id=_uid(user_id),
                        status=outcome,
                        version=version or CURRENT_ONBOARDING_VERSION,
                        overture_seen=True,
                        completed_at=now if outcome == STATUS_COMPLETED else None,
                        skipped_at=now if outcome == STATUS_SKIPPED else None,
                    )
                    db.add(row)
                elif row.status == STATUS_COMPLETED:
                    # Already terminally completed — never downgrade. No-op.
                    return OnboardingService._to_bootstrap(row)
                else:
                    if outcome == STATUS_COMPLETED:
                        row.status = STATUS_COMPLETED
                        if row.completed_at is None:
                            row.completed_at = now
                    else:  # skipped (row currently not_started / in_progress / skipped)
                        row.status = STATUS_SKIPPED
                        if row.skipped_at is None:
                            row.skipped_at = now
                    if version:
                        row.version = version

                await db.commit()
                await db.refresh(row)
                return OnboardingService._to_bootstrap(row)
            except Exception:
                await db.rollback()
                raise

    # --------------------------------------------------------------- progress
    @staticmethod
    async def progress(
        user_id: str,
        *,
        status: Optional[str] = None,
        version: Optional[str] = None,
        step: Optional[str] = None,
        segment: Optional[str] = None,
        starter_slug: Optional[str] = None,
        starter_text: Optional[str] = None,
        overture_seen: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """Persist partial onboarding progress so the flow resumes across
        refreshes and devices.

        Creates the row if missing (the caller is by definition mid-onboarding).
        Terminal states are PRESERVED — progress on a ``completed`` / ``skipped``
        record is a no-op (never re-opens a finished onboarding). Only non-None
        fields are written (partial patch).
        """
        async with AsyncSessionLocal() as db:
            try:
                row = await OnboardingService._get_row(db, user_id, for_update=True)
                now = _now()

                if row is None:
                    row = UserOnboardingState(
                        user_id=_uid(user_id),
                        status=STATUS_IN_PROGRESS,
                        version=version or CURRENT_ONBOARDING_VERSION,
                        overture_seen=False,
                    )
                    db.add(row)

                # Never downgrade a terminal record.
                if row.status in _TERMINAL_STATUSES:
                    return OnboardingService._to_bootstrap(row)

                if status is not None:
                    row.status = status  # API edge constrains this to active states
                if version is not None:
                    row.version = version
                if step is not None:
                    row.step = step
                if segment is not None:
                    row.segment = segment
                if starter_slug is not None:
                    row.starter_slug = starter_slug
                if starter_text is not None:
                    row.starter_text = starter_text
                if overture_seen is not None:
                    row.overture_seen = overture_seen

                # First transition into in_progress stamps started_at once.
                if row.status == STATUS_IN_PROGRESS and row.started_at is None:
                    row.started_at = now

                await db.commit()
                await db.refresh(row)
                return OnboardingService._to_bootstrap(row)
            except Exception:
                await db.rollback()
                raise

    # ------------------------------------------------------------- internals
    @staticmethod
    async def _get_row(
        db: AsyncSession, user_id: str, *, for_update: bool = False
    ) -> Optional[UserOnboardingState]:
        stmt = select(UserOnboardingState).where(
            UserOnboardingState.user_id == _uid(user_id)
        )
        if for_update:
            # Serialize concurrent finish/progress on the same user's row so a
            # racing transaction can't overwrite an already-terminal status it
            # never saw (read-modify-write). Read paths stay lock-free.
            stmt = stmt.with_for_update()
        result = await db.execute(stmt)
        return result.scalar_one_or_none()

    @staticmethod
    def _to_bootstrap(row: Optional[UserOnboardingState]) -> Dict[str, Any]:
        if row is None:
            return OnboardingService._empty_bootstrap()
        return {
            "should_show": _should_show(row.status),
            "status": row.status,
            "version": row.version,
            "step": row.step,
            "segment": row.segment,
            "starter_slug": row.starter_slug,
            "starter_text": row.starter_text,
            "overture_seen": bool(row.overture_seen),
        }

    @staticmethod
    def _empty_bootstrap() -> Dict[str, Any]:
        """Shape returned when no record exists.

        An absent record is treated as ALREADY-ONBOARDED (``should_show: False``)
        — the safe default that keeps unknown/legacy users out of the first-run
        flow. In practice a real authenticated user always has a row (seeded at
        signup, or grandfathered by the rollout backfill), so this is a fallback.
        """
        return {
            "should_show": False,
            "status": STATUS_COMPLETED,
            "version": None,
            "step": None,
            "segment": None,
            "starter_slug": None,
            "starter_text": None,
            "overture_seen": False,
        }
