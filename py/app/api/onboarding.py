"""First-run onboarding API.

Persistent, per-user onboarding eligibility + mutations. The read side also
feeds `GET /auth/me` so the FE gets its `onboarding` object in the initial
authenticated bootstrap — no extra round-trip, no app-before-onboarding flash.
See ``app/services/onboarding_service.py`` for the state machine.
"""
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..core.auth import user_auth_required, AuthResult
from ..services.onboarding_service import OnboardingService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/onboarding", tags=["Onboarding"])


class OnboardingState(BaseModel):
    """The `onboarding` object — mirrored verbatim inside GET /auth/me."""
    should_show: bool
    status: Optional[str] = None
    version: Optional[str] = None
    step: Optional[str] = None
    segment: Optional[str] = None
    starter_slug: Optional[str] = None
    starter_text: Optional[str] = None
    overture_seen: bool = False


class FinishOnboardingRequest(BaseModel):
    # Only the terminal outcomes are accepted here; progress goes to PATCH.
    outcome: str = Field(..., pattern="^(completed|skipped)$")
    version: Optional[str] = None


class ProgressOnboardingRequest(BaseModel):
    # Progress can only set ACTIVE states; terminal transitions go through
    # POST /onboarding/finish so the terminal-safety rules apply in one place.
    status: Optional[str] = Field(default=None, pattern="^(not_started|in_progress)$")
    version: Optional[str] = None
    step: Optional[str] = None
    segment: Optional[str] = None
    starter_slug: Optional[str] = None
    starter_text: Optional[str] = None
    overture_seen: Optional[bool] = None


@router.get("/state", response_model=OnboardingState)
async def get_onboarding_state(
    user: AuthResult = Depends(user_auth_required),
):
    """Current user's onboarding eligibility + state.

    Identical to the `onboarding` object embedded in `GET /auth/me`; provided
    standalone for client-side refreshes (e.g. after a finish/progress call).
    """
    return OnboardingState(**await OnboardingService.get_bootstrap(user.user_id))


@router.post("/finish", response_model=OnboardingState)
async def finish_onboarding(
    request: FinishOnboardingRequest,
    user: AuthResult = Depends(user_auth_required),
):
    """Terminally mark onboarding `completed` or `skipped`.

    Idempotent; a later stale `skipped` never downgrades an already-`completed`
    record. Returns the resulting onboarding state.
    """
    try:
        result = await OnboardingService.finish(
            user.user_id,
            outcome=request.outcome,
            version=request.version,
        )
        return OnboardingState(**result)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            f"[onboarding] finish failed for user {user.user_id}: {e}",
            exc_info=True,
        )
        raise HTTPException(status_code=500, detail="Failed to finish onboarding")


@router.patch("/progress", response_model=OnboardingState)
async def update_onboarding_progress(
    request: ProgressOnboardingRequest,
    user: AuthResult = Depends(user_auth_required),
):
    """Persist partial onboarding progress (step / segment / starter / overture)
    so the flow resumes across refreshes and devices.

    Creates the record if missing; terminal (`completed`/`skipped`) states are
    preserved and never re-opened. Returns the resulting onboarding state.
    """
    try:
        result = await OnboardingService.progress(
            user.user_id,
            status=request.status,
            version=request.version,
            step=request.step,
            segment=request.segment,
            starter_slug=request.starter_slug,
            starter_text=request.starter_text,
            overture_seen=request.overture_seen,
        )
        return OnboardingState(**result)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            f"[onboarding] progress failed for user {user.user_id}: {e}",
            exc_info=True,
        )
        raise HTTPException(
            status_code=500, detail="Failed to update onboarding progress"
        )
