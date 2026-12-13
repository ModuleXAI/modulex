// Modified for the self-hosted version of ModuleX.
'use client'

import { useEffect, useRef } from 'react'
import * as Dialog from '@radix-ui/react-dialog'
import { AnimatePresence, motion, useReducedMotionConfig } from 'motion/react'
import { cn } from '@/lib/utils'
import type { BackendOnboardingState } from '@/lib/onboarding/backend'
import { useOnboarding, type OnboardingController } from '@/hooks/use-onboarding'
import { ONBOARDING_STEPS } from './onboarding-config'
import { EASE, Grain, TopLight } from './luminance'
import { WelcomeOverture } from './welcome-overture'
import { WorkspaceReady } from './workspace-ready'
import { WelcomeStep } from './steps/welcome-step'
import { IntegrationsStep } from './steps/integrations-step'
import { ShowcaseStep } from './steps/showcase-step'
import { StarterStep } from './steps/starter-step'
import { Button as ContinueButton } from '@/components/ui/button'
import { StepHeader } from './steps/step-header'

/**
 * The first-run experience: a focused overlay for backend-eligible users — a
 * one-shot cinematic overture, then 5 steps ending in a skippable plan offer,
 * dissolving into the live composer with the chosen starter planted. Mounted
 * outside SidebarProvider, so the canvas-grid backdrop is painted locally
 * instead of reusing StaticGridBackground (which needs useSidebar).
 */
export function OnboardingExperience({
  onboarding,
}: {
  onboarding: BackendOnboardingState
}) {
  return <OnboardingExperienceView ctrl={useOnboarding(onboarding)} />
}

/**
 * Every step renders inside a panel body of one fixed height (the tallest
 * step — the plan offer), so the dialog never resizes between steps. Content
 * shorter than that is vertically centered; art-rail steps fill the height so
 * their canvas reaches the panel edges. `min-h` (not a hard height) means a
 * step that ever exceeds the reference just grows rather than scrolling, so
 * the zero-scroll contract holds. Value = measured plan-step body height
 * (the plan motif is height-capped so this stays constant across 2- and
 * 3-plan orgs).
 */
const STEP_BODY_MIN_H = 540

/**
 * Presentation half, driven by any OnboardingController — the production hook
 * above, or a scripted controller (dev preview harness).
 */
export function OnboardingExperienceView({
  ctrl,
}: {
  ctrl: OnboardingController
}) {
  const reduced = useReducedMotionConfig()
  const stageRef = useRef<HTMLDivElement>(null)

  // Move focus to the step heading on every step change (and once the
  // overture hands off) so keyboard and screen-reader users get the new
  // context announced. Bounded rAF poll: with mode="wait" the panel mounts
  // only after the overture's exit animation, so the title may not exist on
  // the first frames. The query is scoped to the INCOMING step's container —
  // during the exit animation the outgoing step (with the same title id) is
  // still mounted, and focusing it would announce the old step.
  useEffect(() => {
    if (!ctrl.open || ctrl.showOverture) return
    const selector = ctrl.celebrating
      ? '#onboarding-step-title'
      : `[data-onboarding-step="${ctrl.stepId}"] #onboarding-step-title`
    let attempts = 0
    let frame = requestAnimationFrame(function seek() {
      const title = stageRef.current?.querySelector<HTMLElement>(selector)
      if (title) {
        title.focus({ preventScroll: true })
        return
      }
      if (attempts++ < 60) frame = requestAnimationFrame(seek)
    })
    return () => cancelAnimationFrame(frame)
  }, [ctrl.open, ctrl.showOverture, ctrl.stepId, ctrl.celebrating])

  // Blur-to-sharp step hand-off: outgoing content melts, incoming resolves.
  const slideVariants = {
    enter: (dir: 1 | -1) =>
      reduced
        ? { opacity: 0 }
        : { opacity: 0, x: 24 * dir, filter: 'blur(4px)' },
    center: { opacity: 1, x: 0, filter: 'blur(0px)' },
    exit: (dir: 1 | -1) =>
      reduced
        ? { opacity: 0 }
        : { opacity: 0, x: -24 * dir, filter: 'blur(4px)' },
  }

  return (
    <>
      {ctrl.open && ctrl.showOverture ? (
        <div
          aria-hidden="true"
          className="fixed inset-0 z-[49] bg-[var(--background)]"
        />
      ) : null}
      <Dialog.Root open={ctrl.open} modal>
      <AnimatePresence>
        {ctrl.open && (
          <Dialog.Portal forceMount>
            <Dialog.Overlay asChild forceMount>
              {/* Light scrim + soft blur: the live app reads through as a
                  gently defocused layer; the crisp panel provides the
                  contrast. */}
              <motion.div
                className="fixed inset-0 z-50 bg-background/35 backdrop-blur-[3px]"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                // Slower fade on exit so the app sharpens into focus as the
                // cover dissolves — the back half of the "dive into the app".
                exit={
                  reduced
                    ? { opacity: 0 }
                    : { opacity: 0, transition: { duration: 0.55, ease: EASE } }
                }
                transition={{ duration: reduced ? 0.15 : 0.4, ease: EASE }}
              >
                {/* Cinematic cover: an opaque themed screen that hides the app
                    during the overture (opening) and the workspace-ready outro
                    (closing), so the flow bookends on a clean intro screen. It
                    fades out as the dialog materializes and fades back in as
                    the outro plays; the steps run with it fully transparent
                    (the blurred app showing through). */}
                <motion.div
                  aria-hidden="true"
                  className="absolute inset-0 bg-[var(--background)]"
                  initial={false}
                  animate={{
                    opacity: ctrl.showOverture || ctrl.celebrating ? 1 : 0,
                  }}
                  transition={{ duration: reduced ? 0.15 : 0.5, ease: EASE }}
                />
                <Grain />
              </motion.div>
            </Dialog.Overlay>

            <Dialog.Content
              asChild
              forceMount
              onEscapeKeyDown={(event) => {
                event.preventDefault()
                if (ctrl.celebrating) return
                // No full-flow abort: Escape skips the intro overture, but on a
                // step it's a no-op — the flow advances only through each step's
                // own Skip / Continue affordance.
                if (ctrl.showOverture) ctrl.dismissOverture()
              }}
              onPointerDownOutside={(event) => event.preventDefault()}
              onInteractOutside={(event) => event.preventDefault()}
              aria-labelledby={
                ctrl.showOverture ? undefined : 'onboarding-step-title'
              }
              aria-describedby={
                ctrl.showOverture || ctrl.celebrating
                  ? undefined
                  : 'onboarding-step-desc'
              }
            >
              <div
                ref={stageRef}
                // Scroll container: the panel is a fixed tall size, so on a
                // pathologically short/narrow viewport (landscape phone, <sm
                // width where the plan grid stacks) the inner min-h-full
                // wrapper grows past the viewport and this scrolls instead of
                // clipping unreachable actions. Normal viewports fit — the
                // wrapper centers the panel and never scrolls.
                className="fixed inset-0 z-50 overflow-y-auto outline-none"
              >
                <Dialog.Title className="sr-only">
                  Welcome to ModuleX
                </Dialog.Title>

                <div className="flex min-h-full items-center justify-center p-4">
                <AnimatePresence mode="wait">
                  {ctrl.showOverture ? (
                    <WelcomeOverture
                      key="overture"
                      greetingName={ctrl.greetingName}
                      onDone={ctrl.dismissOverture}
                    />
                  ) : ctrl.celebrating ? (
                    <WorkspaceReady
                      key="celebrate"
                      hasStarter={ctrl.hasStarter}
                    />
                  ) : ctrl.closing ? null : (
                    <motion.div
                      key="panel"
                      // The max-height scale guards use Tailwind 4's `scale`
                      // property, which deliberately COMPOSES with motion's
                      // enter/exit transform — short viewports shrink the
                      // whole panel instead of growing a scrollbar.
                      // Panel uses --bg-app (not the design-system's default
                      // --bg-surface for dialogs): this full-screen takeover
                      // should read as the same tone as the app/sidebar behind
                      // it, not a lighter floating card. Solid (no translucency)
                      // so it matches the app exactly.
                      className="relative flex w-[min(880px,100%)] flex-col overflow-hidden rounded-lg border border-fill-2 bg-[var(--bg-app)] shadow-popover [@media(max-height:760px)]:scale-[0.94] [@media(max-height:660px)]:scale-[0.86] [@media(max-height:600px)]:scale-[0.80]"
                      // Materialize smoothly out of the cinematic cover — a
                      // gentle rise + scale-up, not a snappy spring, so the
                      // hand-off from the intro screen reads as one flowing
                      // motion.
                      initial={
                        reduced
                          ? { opacity: 0 }
                          : { opacity: 0, y: 24, scale: 0.94 }
                      }
                      animate={{ opacity: 1, y: 0, scale: 1 }}
                      exit={
                        reduced
                          ? { opacity: 0 }
                          : { opacity: 0, y: 16, scale: 0.96 }
                      }
                      transition={{
                        duration: reduced ? 0.15 : 0.5,
                        ease: EASE,
                      }}
                    >
                      {/* Panel finish layers: specular top edge + film grain.
                          Painted over the content at 2-10% — imperceptible on
                          text, but the surface stops reading as flat gray. */}
                      <div
                        aria-hidden="true"
                        className="pointer-events-none absolute inset-0 z-10"
                      >
                        <TopLight className="inset-x-8" />
                        <Grain />
                      </div>

                      {/* Chrome row: step progress only (no back/skip/close —
                          each step carries its own Skip / Continue at the
                          bottom). */}
                      <div className="flex items-center px-6 pb-1 pt-4">
                        <div
                          className="flex items-center gap-1"
                          role="progressbar"
                          aria-valuemin={1}
                          aria-valuemax={ONBOARDING_STEPS.length}
                          aria-valuenow={ctrl.stepIndex + 1}
                          aria-label="Onboarding progress"
                        >
                          {ONBOARDING_STEPS.map((id, i) => (
                            <div
                              key={id}
                              className={cn(
                                'h-[3px] rounded-full transition-[width,background-color,box-shadow] duration-300 ease-motion-out',
                                i === ctrl.stepIndex && !ctrl.celebrating
                                  ? 'w-6 bg-foreground [box-shadow:0_0_12px_color-mix(in_oklch,var(--foreground)_35%,transparent)]'
                                  : i < ctrl.stepIndex || ctrl.celebrating
                                    ? 'w-2.5 bg-foreground/25'
                                    : 'w-2.5 bg-border'
                              )}
                            />
                          ))}
                        </div>
                      </div>

                      {/* Step body — one fixed height for every step (the
                          tallest, so the dialog never resizes); shorter steps
                          center their content, taller-than-reference steps grow
                          rather than scroll. */}
                      <div
                        className="flex flex-col px-6 pb-5 pt-2"
                        style={{ minHeight: STEP_BODY_MIN_H }}
                      >
                        <AnimatePresence
                          mode="wait"
                          custom={ctrl.direction}
                          initial={false}
                        >
                            <motion.div
                              key={ctrl.stepId}
                              data-onboarding-step={ctrl.stepId}
                              className="flex flex-1 flex-col"
                              custom={ctrl.direction}
                              variants={slideVariants}
                              initial="enter"
                              animate="center"
                              exit="exit"
                              transition={{ duration: 0.2, ease: EASE }}
                            >
                              {ctrl.stepId === 'welcome' && (
                                <WelcomeStep onSegment={ctrl.selectSegment} />
                              )}
                              {ctrl.stepId === 'integrations' && (
                                <IntegrationsStep
                                  segment={ctrl.segment}
                                  onContinue={ctrl.integrationsDone}
                                />
                              )}
                              {ctrl.stepId === 'showcase' && (
                                <ShowcaseStep
                                  segment={ctrl.segment}
                                  onContinue={ctrl.showcaseDone}
                                />
                              )}
                              {ctrl.stepId === 'starter' && (
                                <StarterStep
                                  segment={ctrl.segment}
                                  onStarter={ctrl.selectStarter}
                                />
                              )}
                              {ctrl.stepId === 'credentials' && (
                                <div className="flex flex-col items-center gap-7">
                                  <StepHeader title="Your workspace is ready"
                                    description="Connect a provider in Tools with your own API key to use AI features. Credentials are encrypted on this installation. Provider charges may apply." />
                                  <ContinueButton onClick={ctrl.completeSetup}>Open workspace</ContinueButton>
                                </div>
                              )}
                            </motion.div>
                        </AnimatePresence>
                      </div>
                    </motion.div>
                  )}
                </AnimatePresence>
                </div>
              </div>
            </Dialog.Content>
          </Dialog.Portal>
        )}
      </AnimatePresence>
      </Dialog.Root>
    </>
  )
}
