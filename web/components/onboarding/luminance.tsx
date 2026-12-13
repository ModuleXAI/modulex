'use client'

import { cn } from '@/lib/utils'

/**
 * The onboarding "deep & luminous" design language — ONE definition, imported
 * by every onboarding surface so the whole flow reads as a single designed
 * piece.
 *
 * 1. PALETTE — bg-tier surfaces layered with `--primary` light (primary is
 *    NEUTRAL in this system: near-white in dark, near-ink in light — so a
 *    "primary bloom" is literal white light in dark and soft ink depth in
 *    light). Chroma comes only from lib/node-colors category hues, kept to
 *    10–25% halos and 60–95% cores. Text ladder: foreground →
 *    --text-secondary → --text-muted.
 * 2. LIGHT & GRADIENT — two reusable treatments: <TopLight> (specular top
 *    hairline) and the bezel pattern (gradient-hairline p-px wrapper,
 *    generalized from the recommended plan card). Radial glows/blooms are
 *    deliberately absent: depth comes from borders, elevation shadows, and
 *    the structural art. White-alpha in TopLight/Grain is the documented
 *    dark:-escape-hatch case: it renders LIGHT (a specular edge / film
 *    grain), not a palette color, and must not auto-flip with the theme.
 * 3. ELEVATION — shadow-popover for the panel; bezels and hairline borders
 *    carry hierarchy; <Grain> removes digital flatness at ~2-3% opacity.
 * 4. MOTION — EASE for micro-transitions, SPRING for arrivals, ~60-80ms
 *    staggers, blur(4px)→sharp entrances. Idle loops (breathing halos,
 *    floats, sonar) are always reduced-motion-gated; reduced still gets the
 *    settled, fully-lit frame.
 */

export const EASE = [0.25, 0.46, 0.45, 0.94] as const

/** Arrival spring — panels, cards, celebration. Settles without wobble. */
export const SPRING = {
  type: 'spring' as const,
  stiffness: 340,
  damping: 30,
  mass: 0.9,
}

/** Reveal cascade rhythm (seconds per item). */
export const STAGGER = 0.07

// Film grain: inline SVG turbulence, tiled at 160px. Neutral (saturate 0) so
// it reads as texture in both themes.
const GRAIN_URL = `url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='160' height='160'><filter id='n'><feTurbulence type='fractalNoise' baseFrequency='0.8' numOctaves='2' stitchTiles='stitch'/><feColorMatrix type='saturate' values='0'/></filter><rect width='100%25' height='100%25' filter='url(%23n)' opacity='0.5'/></svg>")`

/** Faint film grain — kills flat-gray digital surfaces. Decorative only. */
export function Grain({ className }: { className?: string }) {
  return (
    <div
      aria-hidden="true"
      className={cn(
        'pointer-events-none absolute inset-0 opacity-[0.022] dark:opacity-[0.05]',
        className
      )}
      style={{ backgroundImage: GRAIN_URL, backgroundSize: '160px 160px' }}
    />
  )
}

/**
 * Specular top hairline — the edge of a surface catching light. Caller
 * positions it (defaults to the very top, inset from rounded corners).
 */
export function TopLight({ className }: { className?: string }) {
  return (
    <div
      aria-hidden="true"
      className={cn(
        'pointer-events-none absolute inset-x-4 top-0 h-px bg-gradient-to-r from-transparent via-white to-transparent opacity-70 dark:opacity-[0.14]',
        className
      )}
    />
  )
}
