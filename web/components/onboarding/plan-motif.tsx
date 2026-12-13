'use client'

import { useReducedMotionConfig } from 'motion/react'
import { nodeCategoryHex, type NodeCategory } from '@/lib/node-colors'
import { OnboardingArt } from '@/components/onboarding/onboarding-art'

/**
 * Per-tier generative header for the onboarding plan cards: a small node
 * graph whose density grows with the tier (3 → 5 → 8 nodes), each tier keyed
 * to one of the product's node-category hues. Decoration that carries the
 * actual message — more capability, richer graph. Replaces the stock
 * /plan-N-image thumbnails on this surface.
 *
 * The generative fallback carries an accent wash from above, a soft glow
 * pooled around the accent node, and a faint dot grid — a lit specimen plate
 * rather than a flat gray band.
 */

const TIER_ACCENTS: NodeCategory[] = ['tool', 'llm', 'agent']

interface TierGraph {
  /** [x, y, r, isAccent] in a 260×80 box. */
  nodes: [number, number, number, boolean?][]
  edges: string[]
  /** Path the recommended card's signal travels. */
  signal: string
}

const TIER_GRAPHS: TierGraph[] = [
  {
    nodes: [
      [52, 50, 3],
      [130, 32, 3.5, true],
      [208, 48, 3],
    ],
    edges: ['M52,50 C78,40 104,34 130,32', 'M130,32 C156,34 182,40 208,48'],
    signal: 'M52,50 C78,40 104,34 130,32 C156,34 182,40 208,48',
  },
  {
    nodes: [
      [36, 52, 3],
      [98, 28, 3.5, true],
      [128, 58, 3],
      [178, 35, 3],
      [224, 50, 3.5],
    ],
    edges: [
      'M36,52 C58,42 76,33 98,28',
      'M98,28 C110,38 118,48 128,58',
      'M98,28 C126,28 152,30 178,35',
      'M128,58 C160,55 192,52 224,50',
      'M178,35 C194,40 210,45 224,50',
    ],
    signal:
      'M36,52 C58,42 76,33 98,28 C126,28 152,30 178,35 C194,40 210,45 224,50',
  },
  {
    nodes: [
      [28, 48, 3],
      [66, 28, 3],
      [74, 60, 3],
      [118, 40, 3.5, true],
      [152, 62, 3],
      [164, 22, 3],
      [206, 50, 3],
      [236, 30, 3],
    ],
    edges: [
      'M28,48 C40,40 52,33 66,28',
      'M28,48 C42,52 58,57 74,60',
      'M66,28 C84,31 100,35 118,40',
      'M74,60 C88,53 102,46 118,40',
      'M118,40 C130,47 140,55 152,62',
      'M118,40 C132,34 148,26 164,22',
      'M152,62 C170,58 188,54 206,50',
      'M164,22 C188,24 212,26 236,30',
      'M206,50 C216,43 226,36 236,30',
    ],
    signal:
      'M28,48 C40,40 52,33 66,28 C84,31 100,35 118,40 C130,47 140,55 152,62 C170,58 188,54 206,50',
  },
]

export function PlanMotif({
  tier,
  animated = false,
}: {
  /** plan sort_order — clamped into the 3 authored graphs. */
  tier: number
  /** The recommended card gets a traveling signal (motion-safe). */
  animated?: boolean
}) {
  const clamped = Math.min(Math.max(tier + 1, 1), TIER_GRAPHS.length)

  // Generative fallback, shown until the plan-header art lands in
  // /public/onboarding (or if it fails to load). `meet` keeps the graph
  // centered/uncropped when a wider card would otherwise stretch it.
  const motifSvg = (
      <svg
        className="h-full w-full"
        viewBox="0 0 260 80"
        preserveAspectRatio="xMidYMid meet"
        fill="none"
        aria-hidden="true"
      >
      </svg>
  )

  return (
    // Fixed HEIGHT (not aspect ratio) so the plan step's height doesn't depend
    // on the org's plan count (wider cards would otherwise stretch a taller
    // motif); the theme-aware header art (or the fallback) fills it.
    <div className="relative h-[84px] overflow-hidden rounded-lg border border-fill-2 bg-fill-3">
      <OnboardingArt
        light={`plan-${clamped}-image-light.svg`}
        dark={`plan-${clamped}-image-dark.svg`}
        fallback={motifSvg}
      />
    </div>
  )
}
