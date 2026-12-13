'use client'

import { motion, useReducedMotionConfig } from 'motion/react'
import { IconLogo } from '@/components/ui/icons'
import { ToolLogo } from '@/components/ui/tool-logo'
import { EASE, STAGGER } from '@/components/onboarding/luminance'
import type { OnboardingIntegration } from '@/components/onboarding/onboarding-config'

// Stage coordinate space. Tiles are positioned by percentage of this box so
// the constellation compresses gracefully with the panel; the spoke SVG uses
// preserveAspectRatio="none" so lines track the same percentage mapping.
const STAGE = { w: 640, h: 300 }
const CENTER = { x: 320, y: 150 }
const TILE = 44
const HUB = 56

/**
 * Hand-tuned slots — an inner and an outer ring with organic jitter, ordered
 * for the reveal cascade (inner ring blooms first, then the outer). Every
 * pair keeps ≥50px center distance at full width so 44px tiles never touch.
 */
const SLOTS: [number, number][] = [
  [218, 92],
  [410, 88],
  [448, 180],
  [196, 186],
  [316, 238],
  [252, 30],
  [452, 34],
  [90, 106],
  [550, 106],
  [98, 205],
  [536, 218],
  [230, 270],
]

/** Gently curved spoke from the hub to a slot (deterministic bow per index). */
function spokePath([x, y]: [number, number], i: number): string {
  const mx = (CENTER.x + x) / 2
  const my = (CENTER.y + y) / 2
  const dx = x - CENTER.x
  const dy = y - CENTER.y
  const len = Math.hypot(dx, dy) || 1
  const sign = i % 2 === 0 ? 1 : -1
  return `M ${CENTER.x} ${CENTER.y} Q ${mx + (-dy / len) * 14 * sign} ${my + (dx / len) * 14 * sign} ${x} ${y}`
}

// Double-bezel tile chrome (deep & luminous language): a gradient hairline
// shell around a surface core whose top edge catches light.
const TILE_SHELL =
  'rounded-[13px] bg-gradient-to-b from-border/80 to-border/30 p-px shadow-sm'
const TILE_CORE =
  'flex items-center justify-center rounded-xl bg-[var(--bg-surface)] [box-shadow:inset_0_1px_0_rgba(255,255,255,0.55)] dark:[box-shadow:inset_0_1px_0_rgba(255,255,255,0.07)]'

/**
 * "Everything you can connect": provider logos bloom outward from a ModuleX
 * hub, each on its own spoke of light — the spokes fade with distance from
 * the hub (a radial primary gradient), so the graph reads as energy
 * radiating outward. Purely visual (aria-hidden); the step copy carries the
 * names. Reduced motion renders the settled constellation instantly. Below
 * sm the rings collapse to a simple wrapped row of chips.
 */
export function IntegrationConstellation({
  integrations,
}: {
  integrations: OnboardingIntegration[]
}) {
  const reduced = useReducedMotionConfig()
  const shown = integrations.slice(0, SLOTS.length)

  return (
    <div aria-hidden="true">
      {/* Constellation (≥sm) */}
      <div className="relative mx-auto hidden h-[300px] w-full max-w-[640px] select-none sm:block">
        <svg
          className="absolute inset-0 h-full w-full"
          viewBox={`0 0 ${STAGE.w} ${STAGE.h}`}
          preserveAspectRatio="none"
          fill="none"
        >
          {shown.map((integration, i) => (
            <motion.path
              key={integration.slug}
              d={spokePath(SLOTS[i], i)}
              stroke="currentColor"
              className="text-border"
              opacity="0.8"
              strokeWidth={1}
              strokeLinecap="round"
              initial={reduced ? { pathLength: 1 } : { pathLength: 0 }}
              animate={{ pathLength: 1 }}
              transition={{
                duration: 0.5,
                delay: reduced ? 0 : 0.15 + i * STAGGER,
                ease: EASE,
              }}
            />
          ))}
        </svg>

        {/* Hub — ModuleX at the center of the stack */}
        <div
          className="absolute left-1/2 top-1/2"
          style={{ marginLeft: -HUB / 2, marginTop: -HUB / 2 }}
        >
          {/* Sonar ping: a hairline echo of the hub expands and dissolves. */}
          {!reduced && (
            <motion.span
              className="absolute inset-0 rounded-2xl border border-primary/30"
              initial={{ opacity: 0, scale: 1 }}
              animate={{ opacity: [0, 0.7, 0], scale: [1, 1.9, 1.9] }}
              transition={{
                duration: 3,
                delay: 1.6,
                repeat: Infinity,
                repeatDelay: 2.4,
                ease: 'easeOut',
                times: [0, 0.12, 1],
              }}
            />
          )}
          <motion.div
            className="relative size-14 rounded-[17px] bg-gradient-to-b from-border to-border/40 p-px shadow-md"
            initial={reduced ? false : { opacity: 0, scale: 0.8 }}
            animate={{ opacity: 1, scale: 1 }}
            transition={{ duration: 0.4, delay: 0.05, ease: EASE }}
          >
            <span className="flex h-full w-full items-center justify-center rounded-2xl bg-gradient-to-b from-[var(--bg-elevated)] to-[var(--bg-surface)] text-foreground [box-shadow:inset_0_1px_0_rgba(255,255,255,0.6)] dark:[box-shadow:inset_0_1px_0_rgba(255,255,255,0.08)]">
              <IconLogo className="size-7" />
            </span>
          </motion.div>
        </div>

        {/* Provider tiles pop onto their spokes, then idle with a slow float */}
        {shown.map((integration, i) => {
          const [x, y] = SLOTS[i]
          return (
            <motion.div
              key={integration.slug}
              className="absolute"
              style={{
                left: `calc(${(x / STAGE.w) * 100}% - ${TILE / 2}px)`,
                top: `calc(${(y / STAGE.h) * 100}% - ${TILE / 2}px)`,
              }}
              initial={
                reduced
                  ? false
                  : { opacity: 0, scale: 0.5, filter: 'blur(4px)' }
              }
              animate={{ opacity: 1, scale: 1, filter: 'blur(0px)' }}
              transition={{
                duration: 0.45,
                delay: reduced ? 0 : 0.3 + i * STAGGER,
                ease: EASE,
              }}
            >
              <motion.div
                className={TILE_SHELL}
                animate={reduced ? undefined : { y: [0, -3, 0] }}
                transition={{
                  duration: 5.5 + (i % 3),
                  delay: 1.4 + i * 0.25,
                  repeat: Infinity,
                  ease: 'easeInOut',
                }}
              >
                <div className={`size-[42px] ${TILE_CORE}`}>
                  <ToolLogo
                    toolName={integration.name}
                    logo={integration.logo}
                    customSize={22}
                  />
                </div>
              </motion.div>
            </motion.div>
          )
        })}
      </div>

      {/* Compact fallback (<sm): a wrapped row of chips */}
      <div className="flex flex-wrap items-center justify-center gap-2 py-6 sm:hidden">
        {shown.map((integration, i) => (
          <motion.span
            key={integration.slug}
            className={TILE_SHELL}
            initial={reduced ? false : { opacity: 0, scale: 0.7 }}
            animate={{ opacity: 1, scale: 1 }}
            transition={{
              duration: 0.3,
              delay: reduced ? 0 : i * 0.04,
              ease: EASE,
            }}
          >
            <span className={`size-10 ${TILE_CORE}`}>
              <ToolLogo
                toolName={integration.name}
                logo={integration.logo}
                customSize={20}
              />
            </span>
          </motion.span>
        ))}
      </div>
    </div>
  )
}
