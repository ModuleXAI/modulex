// Modified for the self-hosted version of ModuleX.
'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { usePathname } from 'next/navigation'
import { useUser } from '@/lib/auth/local-user'
import { useReducedMotionConfig } from 'motion/react'
import { track } from '@/lib/analytics'
import {
  finishOnboarding,
  readOnboardingRecord,
  writeOnboardingRecord,
  type OnboardingRecord,
} from '@/lib/onboarding/storage'
import {
  finishBackendOnboarding,
  patchBackendOnboardingProgress,
  type OnboardingProgressPayload,
} from '@/lib/onboarding/api'
import type { BackendOnboardingState } from '@/lib/onboarding/backend'
import {
  getInitialOnboardingState,
  getOnboardingOpenDelay,
  isSafeOnboardingRoute,
} from '@/lib/onboarding/startup'
import { markOnboardingSeedPrompt } from '@/lib/onboarding/seed-prompt'
import {
  ONBOARDING_STEPS,
  type OnboardingStepId,
  type SegmentId,
} from '@/components/onboarding/onboarding-config'

const CELEBRATE_MS = 3200
// Outro dissolve: how long the cinematic + cover animate out (in sync) before
// the dialog unmounts, so the text leaves with the background.
const CLOSE_ANIM_MS = 550

function isSegmentId(value: string | null): value is SegmentId {
  return (
    value === 'research' ||
    value === 'content' ||
    value === 'data_ops' ||
    value === 'dev' ||
    value === 'personal'
  )
}

function stepIndexFor(step: string | null): number {
  const index = ONBOARDING_STEPS.indexOf(step as OnboardingStepId)
  return index >= 0 ? index : 0
}

function stepIdForIndex(index: number): OnboardingStepId {
  return ONBOARDING_STEPS[
    Math.min(Math.max(index, 0), ONBOARDING_STEPS.length - 1)
  ]
}

function recordFromBackend(
  onboarding: BackendOnboardingState
): OnboardingRecord | null {
  if (!onboarding.shouldShow) return null
  return {
    version: 1,
    status: 'pending',
    step: stepIndexFor(onboarding.step),
    segment: isSegmentId(onboarding.segment) ? onboarding.segment : null,
    starterSlug: onboarding.starterSlug,
    starterText: onboarding.starterText,
    overtureSeen: onboarding.overtureSeen,
  }
}

export interface OnboardingController {
  open: boolean
  stepId: OnboardingStepId
  stepIndex: number
  direction: 1 | -1
  segment: SegmentId | null
  celebrating: boolean
  /**
   * The outro is dissolving — the workspace-ready cinematic and the cover
   * animate out together (dialog still mounted) before the final unmount, so
   * the text leaves WITH the background instead of hard-cutting over the app.
   */
  closing: boolean
  /** True when a starter prompt will be planted at handoff. */
  hasStarter: boolean
  /**
   * Cinematic welcome overture — true only on the very first open of a
   * brand-new user at step 0 (never on resume/reload, never under reduced
   * motion). The shell holds the dialog panel until it is dismissed.
   */
  showOverture: boolean
  dismissOverture: () => void
  /** Clerk first name for the overture greeting; null → generic greeting. */
  greetingName: string | null
  selectSegment: (segment: SegmentId | null) => void
  integrationsDone: () => void
  showcaseDone: () => void
  selectStarter: (starter: { slug: string; text: string } | null) => void
  skip: () => void
  completeSetup: () => void
  back: () => void
}

export function useOnboarding(
  onboarding: BackendOnboardingState
): OnboardingController {
  const { user, isLoaded } = useUser()
  const pathname = usePathname()
  const reduced = useReducedMotionConfig()
  const startupState = getInitialOnboardingState({
    shouldShow: onboarding.shouldShow,
    pathname,
    reducedMotion: reduced,
    step: onboarding.step,
    overtureSeen: onboarding.overtureSeen,
  })
  const initialRecord = recordFromBackend(onboarding)

  const [open, setOpen] = useState(() => startupState.open)
  const [stepIndex, setStepIndex] = useState(() => initialRecord?.step ?? 0)
  const [direction, setDirection] = useState<1 | -1>(1)
  const [segment, setSegment] = useState<SegmentId | null>(
    () => (initialRecord?.segment as SegmentId | null) ?? null
  )
  const [starterSlug, setStarterSlug] = useState<string | null>(
    () => initialRecord?.starterSlug ?? null
  )
  const [starterText, setStarterText] = useState<string | null>(
    () => initialRecord?.starterText ?? null
  )
  const [overtureSeen, setOvertureSeen] = useState(
    () => initialRecord?.overtureSeen ?? false
  )
  const [celebrating, setCelebrating] = useState(false)
  const [closing, setClosing] = useState(false)
  const [showOverture, setShowOverture] = useState(
    () => startupState.showOverture
  )

  const userId = isLoaded ? (user?.id ?? null) : null
  const doneRef = useRef(false)
  const startedTrackedRef = useRef(false)
  const celebrateTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  const persist = useCallback(
    (patch: Partial<OnboardingRecord>) => {
      if (!userId) return
      const current = readOnboardingRecord(localStorage, userId)
      if (!current || current.status === 'done') return
      writeOnboardingRecord(localStorage, userId, { ...current, ...patch })
    },
    [userId]
  )

  const persistBackendProgress = useCallback(
    (patch: Partial<OnboardingProgressPayload> = {}) => {
      if (!onboarding.shouldShow) return
      void patchBackendOnboardingProgress({
        version: onboarding.version,
        step: ONBOARDING_STEPS[stepIndex],
        segment,
        starter_slug: starterSlug,
        starter_text: starterText,
        overture_seen: overtureSeen,
        ...patch,
      }).catch(() => undefined)
    },
    [
      onboarding.shouldShow,
      onboarding.version,
      stepIndex,
      segment,
      starterSlug,
      starterText,
      overtureSeen,
    ]
  )

  useEffect(() => {
    if (!userId) return
    const record = recordFromBackend(onboarding)
    if (record) writeOnboardingRecord(localStorage, userId, record)
  }, [userId, onboarding])

  const syncPendingRecord = useCallback((record: OnboardingRecord) => {
    const step = Math.min(
      Math.max(record.step, 0),
      ONBOARDING_STEPS.length - 1
    )
    setStepIndex(step)
    setSegment((record.segment as SegmentId | null) ?? null)
    setStarterSlug(record.starterSlug)
    setStarterText(record.starterText)
    setOvertureSeen(!!record.overtureSeen)
    if (
      record.step === 0 &&
      record.segment === null &&
      !startedTrackedRef.current
    ) {
      startedTrackedRef.current = true
      track('onboarding_started')
    }
  }, [])

  useEffect(() => {
    if (
      !userId ||
      !onboarding.shouldShow ||
      !open ||
      doneRef.current ||
      celebrating
    ) {
      return
    }
    if (!isSafeOnboardingRoute(pathname)) return
    const record = readOnboardingRecord(localStorage, userId)

    let cancelled = false
    if (!record || record.status !== 'pending') {
      queueMicrotask(() => {
        if (cancelled) return
        setOpen(false)
        setShowOverture(false)
      })
      return () => {
        cancelled = true
      }
    }

    let recordToSync = record
    if (
      showOverture &&
      record.step === 0 &&
      record.segment === null &&
      !record.overtureSeen
    ) {
      recordToSync = {
        ...record,
        overtureSeen: true,
      }
      writeOnboardingRecord(localStorage, userId, recordToSync)
      persistBackendProgress({
        step: stepIdForIndex(record.step),
        segment: (record.segment as SegmentId | null) ?? null,
        starter_slug: record.starterSlug,
        starter_text: record.starterText,
        overture_seen: true,
      })
    }
    queueMicrotask(() => {
      if (!cancelled) syncPendingRecord(recordToSync)
    })
    return () => {
      cancelled = true
    }
  }, [
    userId,
    onboarding.shouldShow,
    open,
    celebrating,
    pathname,
    showOverture,
    syncPendingRecord,
    persistBackendProgress,
  ])

  // Open/resume decision. Re-evaluated on navigation so a pending record
  // eventually opens when the user reaches a safe route.
  useEffect(() => {
    if (
      !userId ||
      !onboarding.shouldShow ||
      open ||
      doneRef.current ||
      celebrating
    ) {
      return
    }
    if (!isSafeOnboardingRoute(pathname)) return
    const record = readOnboardingRecord(localStorage, userId)
    if (!record || record.status !== 'pending') return

    const timer = setTimeout(
      () => {
        let recordToOpen = record
        // The overture is a one-shot: gated on the fresh-armed record (step 0,
        // nothing chosen, never shown before) and skipped entirely under
        // reduced motion. `overtureSeen` persists immediately so a mid-overture
        // reload resumes straight into the dialog, never a replay.
        if (
          record.step === 0 &&
          record.segment === null &&
          !record.overtureSeen
        ) {
          recordToOpen = {
            ...record,
            overtureSeen: true,
          }
          writeOnboardingRecord(localStorage, userId, recordToOpen)
          persistBackendProgress({
            step: stepIdForIndex(record.step),
            segment: (record.segment as SegmentId | null) ?? null,
            starter_slug: record.starterSlug,
            starter_text: record.starterText,
            overture_seen: true,
          })
          if (!reduced) setShowOverture(true)
        }
        syncPendingRecord(recordToOpen)
        setOpen(true)
      },
      getOnboardingOpenDelay({
        startsImmediately: startupState.open,
        reducedMotion: reduced,
      })
    )
    return () => clearTimeout(timer)
  }, [
    userId,
    onboarding.shouldShow,
    pathname,
    open,
    celebrating,
    reduced,
    startupState.open,
    syncPendingRecord,
    persistBackendProgress,
  ])

  // Funnel: every shown step is a step_viewed (on open and on each move).
  useEffect(() => {
    if (!open || celebrating) return
    track('onboarding_step_viewed', {
      step_id: ONBOARDING_STEPS[stepIndex],
      step_index: stepIndex,
    })
  }, [open, celebrating, stepIndex])

  useEffect(() => {
    return () => {
      if (celebrateTimerRef.current) clearTimeout(celebrateTimerRef.current)
    }
  }, [])

  const goTo = useCallback(
    (
      index: number,
      dir: 1 | -1,
      localPatch: Partial<OnboardingRecord> = {},
      progressPatch: Partial<OnboardingProgressPayload> = {}
    ) => {
      setDirection(dir)
      setStepIndex(index)
      persist({ step: index, ...localPatch })
      persistBackendProgress({
        step: stepIdForIndex(index),
        ...progressPatch,
      })
    },
    [persist, persistBackendProgress]
  )

  // Forward transitions derive the target from the current position in
  // ONBOARDING_STEPS — never hardcode indices, so inserting a step can't
  // silently cross-wire the flow.
  const advance = useCallback(
    (
      localPatch?: Partial<OnboardingRecord>,
      progressPatch?: Partial<OnboardingProgressPayload>
    ) => {
      goTo(
        Math.min(stepIndex + 1, ONBOARDING_STEPS.length - 1),
        1,
        localPatch,
        progressPatch
      )
    },
    [stepIndex, goTo]
  )

  const close = useCallback(() => {
    doneRef.current = true
    setOpen(false)
    setCelebrating(false)
    setClosing(false)
  }, [])

  const finish = useCallback(
    async (outcome: 'completed' | 'skipped') => {
      if (userId) finishOnboarding(localStorage, userId, outcome)
      await finishBackendOnboarding(outcome, onboarding.version).catch(
        () => undefined
      )
    },
    [userId, onboarding.version]
  )

  const trackCompleted = useCallback(
    (withStarter: string | null) => {
      track('onboarding_completed', {
        segment: segment ?? 'none',
        starter_selected: !!withStarter,
      })
    },
    [segment]
  )

  const celebrate = useCallback(() => {
    void finish('completed')
    trackCompleted(starterText)
    if (reduced) {
      close()
      if (starterText) markOnboardingSeedPrompt(starterText)
      return
    }
    setCelebrating(true)
    celebrateTimerRef.current = setTimeout(() => {
      // Start the outro dissolve: drop celebrating so the cinematic exits and
      // the cover fades (both while still mounted), plant the starter prompt so
      // it's ready the instant the app is revealed, then unmount once the
      // dissolve has played out.
      setCelebrating(false)
      setClosing(true)
      if (starterText) markOnboardingSeedPrompt(starterText)
      celebrateTimerRef.current = setTimeout(close, CLOSE_ANIM_MS)
    }, CELEBRATE_MS)
  }, [finish, trackCompleted, starterText, reduced, close])

  const selectSegment = useCallback(
    (next: SegmentId | null) => {
      setSegment(next)
      track('onboarding_segment_selected', { segment: next ?? 'none' })
      advance(
        { segment: next },
        {
          segment: next,
        }
      )
    },
    [advance]
  )

  const integrationsDone = useCallback(() => {
    advance()
  }, [advance])

  const showcaseDone = useCallback(() => {
    advance()
  }, [advance])

  const selectStarter = useCallback(
    (starter: { slug: string; text: string } | null) => {
      setStarterSlug(starter?.slug ?? null)
      setStarterText(starter?.text ?? null)
      if (starter) {
        track('onboarding_starter_selected', { starter_slug: starter.slug })
      }
      advance(
        {
          starterSlug: starter?.slug ?? null,
          starterText: starter?.text ?? null,
        },
        {
          starter_slug: starter?.slug ?? null,
          starter_text: starter?.text ?? null,
        }
      )
    },
    [advance]
  )

  const skip = useCallback(() => {
    track('onboarding_skipped', {
      step_id: ONBOARDING_STEPS[stepIndex],
      step_index: stepIndex,
    })
    void finish('skipped')
    close()
  }, [stepIndex, finish, close])

  const back = useCallback(() => {
    if (stepIndex > 0) goTo(stepIndex - 1, -1)
  }, [stepIndex, goTo])

  const dismissOverture = useCallback(() => {
    setShowOverture(false)
  }, [])

  return {
    open,
    stepId: ONBOARDING_STEPS[stepIndex],
    stepIndex,
    direction,
    segment,
    celebrating,
    closing,
    hasStarter: !!starterText,
    showOverture,
    dismissOverture,
    greetingName: user?.firstName ?? null,
    selectSegment,
    integrationsDone,
    showcaseDone,
    selectStarter,
    skip,
    completeSetup: celebrate,
    back,
  }
}
