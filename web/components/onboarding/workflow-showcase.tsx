'use client'

import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { motion, useReducedMotionConfig } from 'motion/react'
import { cn } from '@/lib/utils'
import { nodeCategoryHex, type NodeCategory } from '@/lib/node-colors'
import { statusDotClass } from '@/lib/status-styles'
import { EASE, Grain } from './luminance'
import type { ShowcaseNodeSpec, ShowcaseScript } from './onboarding-config'

type Phase = 'prompt' | 'nodes' | 'edges' | 'run' | 'settled'
const TYPE_MS = 24
const NODE_STAGGER_MS = 260
const EDGE_STAGGER_MS = 200
const RUN_STEP_MS = 420

const PHASE_CAPTIONS: { key: string; label: string; phases: Phase[] }[] = [
  { key: 'planning', label: 'Planning', phases: ['prompt'] },
  { key: 'nodes', label: 'Nodes', phases: ['nodes'] },
  { key: 'connections', label: 'Connections', phases: ['edges'] },
  { key: 'run', label: 'Run', phases: ['run', 'settled'] },
]

interface StageRect {
  w: number
  h: number
}

// The SHOWCASE_SCRIPTS anchor grids are authored against these exact sizes —
// growing a card re-introduces collisions (see the grid note in the config).
function nodeDims(spec: ShowcaseNodeSpec, scale: number) {
  const isPill = spec.category === 'start' || spec.category === 'end'
  return {
    w: (isPill ? 52 : 116) * scale,
    h: (isPill ? 22 : 42) * scale,
  }
}

/** Top-left px position, clamped so the node never overflows the stage. */
function nodePos(spec: ShowcaseNodeSpec, rect: StageRect, scale: number) {
  const { w, h } = nodeDims(spec, scale)
  return {
    left: Math.min((spec.x / 100) * rect.w, rect.w - w - 4),
    top: Math.min((spec.y / 100) * rect.h, rect.h - h - 4),
    w,
    h,
  }
}

export function WorkflowShowcase({
  script,
  onSettled,
}: {
  script: ShowcaseScript
  onSettled?: () => void
}) {
  // Config-aware variant: honors the app-level MotionConfig (reducedMotion
  // "user" in production) as well as the OS setting.
  const reduced = useReducedMotionConfig()
  const stageRef = useRef<HTMLDivElement>(null)
  const [rect, setRect] = useState<StageRect>({ w: 0, h: 0 })
  const [timeline, setTimeline] = useState<{
    phase: Phase
    typedChars: number
    runIndex: number
  }>(() =>
    reduced
      ? {
          phase: 'settled',
          typedChars: script.prompt.length,
          runIndex: script.nodes.length,
        }
      : { phase: 'prompt', typedChars: 0, runIndex: -1 }
  )
  const { phase, typedChars, runIndex } = timeline
  const settledRef = useRef(false)

  useLayoutEffect(() => {
    const el = stageRef.current
    if (!el) return
    const measure = () =>
      setRect({ w: el.clientWidth, h: el.clientHeight })
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(el)
    return () => observer.disconnect()
  }, [])

  // Scripted timeline driven by ONE rAF clock: typing, phase, and run pulse
  // are all pure functions of elapsed time, so they can never desynchronize
  // (timer-based phases + interval-based typing drift apart under browser
  // throttling). Reduced motion skips straight to the settled end-state.
  useEffect(() => {
    if (reduced) return
    const promptEnd = script.prompt.length * TYPE_MS + 350
    const nodesEnd = promptEnd + script.nodes.length * NODE_STAGGER_MS + 500
    const edgesEnd = nodesEnd + script.edges.length * EDGE_STAGGER_MS + 400
    const runEnd = edgesEnd + script.nodes.length * RUN_STEP_MS + 300

    const start = performance.now()
    let frame = 0
    const tick = (now: number) => {
      const t = now - start
      const next = {
        typedChars: Math.min(script.prompt.length, Math.floor(t / TYPE_MS)),
        phase:
          t < promptEnd
            ? ('prompt' as const)
            : t < nodesEnd
              ? ('nodes' as const)
              : t < edgesEnd
                ? ('edges' as const)
                : t < runEnd
                  ? ('run' as const)
                  : ('settled' as const),
        runIndex:
          t < edgesEnd
            ? -1
            : Math.min(
                script.nodes.length,
                Math.floor((t - edgesEnd) / RUN_STEP_MS)
              ),
      }
      setTimeline((prev) =>
        prev.phase === next.phase &&
        prev.typedChars === next.typedChars &&
        prev.runIndex === next.runIndex
          ? prev
          : next
      )
      if (t < runEnd + 100) frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [reduced, script])

  useEffect(() => {
    if (phase === 'settled' && !settledRef.current) {
      settledRef.current = true
      onSettled?.()
    }
  }, [phase, onSettled])

  const scale = rect.w > 0 && rect.w < 480 ? 0.8 : 1
  const nodesVisible = phase !== 'prompt'
  const edgesVisible = phase === 'edges' || phase === 'run' || phase === 'settled'
  const nodeIndexById = new Map(script.nodes.map((n, i) => [n.id, i]))

  return (
    <div className="mx-auto w-full max-w-[520px]">
      <motion.div
        ref={stageRef}
        aria-hidden="true"
        className="relative aspect-[16/9] w-full overflow-hidden rounded-xl border border-fill-2 bg-[var(--bg-app)]/60"
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        transition={{ duration: 0.2, ease: EASE }}
      >
        {/* Canvas dot grid */}
        <div
          className="absolute inset-0 text-foreground opacity-[0.06]"
          style={{
            backgroundImage:
              'radial-gradient(circle, currentColor 1px, transparent 1px)',
            backgroundSize: '20px 20px',
          }}
        />
        {/* Stage depth: a specular top edge, an inner vignette, and film
            grain — a finished viewport, not a flat well. */}
        <div
          aria-hidden="true"
          className="absolute inset-0 rounded-xl [box-shadow:inset_0_1px_0_rgba(255,255,255,0.5),inset_0_0_48px_rgba(0,0,0,0.05)] dark:[box-shadow:inset_0_1px_0_rgba(255,255,255,0.05),inset_0_0_56px_rgba(0,0,0,0.4)]"
        />
        <Grain />

        {/* The "user prompt" typing in */}
        <div className="absolute left-4 right-4 top-3 flex items-baseline gap-1.5">
          <span className="text-[13px] italic leading-snug text-muted-foreground">
            {script.prompt.slice(0, typedChars)}
          </span>
          {phase === 'prompt' && (
            <span className="inline-block h-3.5 w-px shrink-0 self-center bg-foreground/60" />
          )}
        </div>

        {/* Edges */}
        {rect.w > 0 && (
          <svg
            className="absolute inset-0"
            width={rect.w}
            height={rect.h}
            viewBox={`0 0 ${rect.w} ${rect.h}`}
            fill="none"
          >
            {edgesVisible &&
              script.edges.map(([fromId, toId], i) => {
                const from = script.nodes.find((n) => n.id === fromId)
                const to = script.nodes.find((n) => n.id === toId)
                if (!from || !to) return null
                const a = nodePos(from, rect, scale)
                const b = nodePos(to, rect, scale)
                const x1 = a.left + a.w
                const y1 = a.top + a.h / 2
                const x2 = b.left
                const y2 = b.top + b.h / 2
                const targetIdx = nodeIndexById.get(toId) ?? 0
                const passed = runIndex > targetIdx
                return (
                  <motion.path
                    key={`${fromId}-${toId}`}
                    d={`M ${x1} ${y1} C ${x1 + 40} ${y1}, ${x2 - 40} ${y2}, ${x2} ${y2}`}
                    strokeWidth={1.25}
                    strokeLinecap="round"
                    className={cn(
                      'transition-colors duration-300',
                      passed ? 'stroke-(--status-success-1)/60' : 'stroke-border'
                    )}
                    initial={reduced ? { pathLength: 1 } : { pathLength: 0 }}
                    animate={{ pathLength: 1 }}
                    transition={{
                      duration: 0.35,
                      delay: reduced ? 0 : i * (EDGE_STAGGER_MS / 1000),
                      ease: EASE,
                    }}
                  />
                )
              })}
          </svg>
        )}

        {/* Nodes */}
        {rect.w > 0 &&
          nodesVisible &&
          script.nodes.map((spec, i) => {
            const pos = nodePos(spec, rect, scale)
            const isPill = spec.category === 'start' || spec.category === 'end'
            const active = phase === 'run' && runIndex === i
            const done =
              runIndex > i || phase === 'settled'
            const accent = isPill
              ? null
              : nodeCategoryHex[spec.category as NodeCategory]
            return (
              <motion.div
                key={spec.id}
                className="absolute"
                style={{ left: pos.left, top: pos.top, width: pos.w }}
                initial={
                  reduced
                    ? { opacity: 1 }
                    : { opacity: 0, scale: 0.85, y: 6 }
                }
                animate={{
                  opacity: 1,
                  scale: active ? 1.04 : 1,
                  y: 0,
                }}
                transition={
                  reduced
                    ? { duration: 0 }
                    : {
                        type: 'spring',
                        stiffness: 380,
                        damping: 26,
                        delay: phase === 'nodes' ? i * (NODE_STAGGER_MS / 1000) : 0,
                      }
                }
              >
                {isPill ? (
                  <div
                    className={cn(
                      'flex items-center justify-center rounded-full border px-2.5 py-0.5 font-mono text-[11px] lowercase leading-none',
                      spec.category === 'start'
                        ? 'border-(--status-success-br) bg-(--status-success-0) text-(--status-success-1)'
                        : 'border-(--status-danger-br) bg-(--status-danger-0) text-(--status-danger-1)'
                    )}
                  >
                    {spec.category}
                  </div>
                ) : (
                  <div className="relative">
                    <div
                      className={cn(
                        'relative overflow-hidden rounded-md border bg-[var(--bg-surface)] px-2.5 py-1.5 pl-3 transition-colors duration-300',
                        '[box-shadow:inset_0_1px_0_rgba(255,255,255,0.45),0_1px_2px_rgba(0,0,0,0.06)] dark:[box-shadow:inset_0_1px_0_rgba(255,255,255,0.06),0_2px_6px_rgba(0,0,0,0.35)]',
                        active ? 'border-fill-1' : 'border-fill-2'
                      )}
                    >
                    {/* Category accent — a slim edge in the node hue. */}
                    <span
                      aria-hidden="true"
                      className="absolute inset-y-0 left-0 w-[2.5px] opacity-80"
                      style={{ background: accent ?? undefined }}
                    />
                    <div className="flex items-center justify-between gap-1.5">
                      <span className="truncate text-[11px] font-medium leading-[14px] text-foreground">
                        {spec.title}
                      </span>
                      <span
                        className={cn(
                          'size-1.5 shrink-0 rounded-full transition-colors duration-300',
                          done
                            ? statusDotClass.success
                            : active
                              ? cn(statusDotClass.processing, 'motion-safe:animate-pulse')
                              : 'bg-border'
                        )}
                      />
                    </div>
                      {spec.subtitle && (
                        <div className="mt-px truncate text-[11px] leading-[14px] text-muted-foreground">
                          {spec.subtitle}
                        </div>
                      )}
                    </div>
                  </div>
                )}
              </motion.div>
            )
          })}

        {/* Result chip */}
        {phase === 'settled' && (
          <motion.div
            className="absolute bottom-3 right-3 rounded-md border border-(--status-success-br) bg-(--status-success-0) px-2.5 py-1 text-[11px] text-(--status-success-1) [box-shadow:0_0_18px_-2px_color-mix(in_oklch,var(--status-success-1)_35%,transparent)]"
            initial={reduced ? { opacity: 0 } : { opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.22, ease: EASE }}
          >
            {script.result}
          </motion.div>
        )}
      </motion.div>

      {/* Phase caption strip */}
      <div className="mt-2.5 flex items-center justify-center gap-2.5">
        {PHASE_CAPTIONS.map((caption, idx) => {
          const isActive = caption.phases.includes(phase)
          const captionOrder = PHASE_CAPTIONS.findIndex((c) =>
            c.phases.includes(phase)
          )
          const isPast = idx < captionOrder
          return (
            <span key={caption.key} className="flex items-center gap-2.5">
              {idx > 0 && (
                <span
                  aria-hidden="true"
                  className="size-0.5 rounded-full bg-border"
                />
              )}
              <span
                className={cn(
                  'text-xs transition-colors duration-fast ease-motion-out',
                  isActive
                    ? 'font-medium text-foreground'
                    : isPast
                      ? 'text-muted-foreground'
                      : 'text-muted-foreground/50'
                )}
              >
                {caption.label}
              </span>
            </span>
          )
        })}
      </div>
    </div>
  )
}
