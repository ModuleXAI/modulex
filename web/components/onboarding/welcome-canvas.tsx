'use client'

import { motion, useReducedMotionConfig } from 'motion/react'
import { cn } from '@/lib/utils'
import { nodeCategoryHex } from '@/lib/node-colors'
import { EASE } from './luminance'

// An organic constellation in the product's node-category hues — the workflow
// canvas as landscape rather than diagram. Coordinates live in a 300×460 box
// (the welcome rail's proportions) and slice-scale with the container.
const NODES = [
  { id: 'llm', x: 64, y: 118, r: 4, hex: nodeCategoryHex.llm },
  { id: 'agent', x: 176, y: 76, r: 3.5, hex: nodeCategoryHex.agent },
  { id: 'tool', x: 236, y: 182, r: 4, hex: nodeCategoryHex.tool },
  { id: 'transformer', x: 92, y: 252, r: 3, hex: nodeCategoryHex.transformer },
  { id: 'conditional', x: 202, y: 304, r: 3.5, hex: nodeCategoryHex.conditional },
  { id: 'knowledge', x: 142, y: 386, r: 3, hex: nodeCategoryHex.knowledge },
  { id: 'guardrails', x: 52, y: 334, r: 3, hex: nodeCategoryHex.guardrails },
] as const

const EDGES = [
  'M64,118 C104,88 136,81 176,76',
  'M176,76 C216,96 231,142 236,182',
  'M64,118 C69,168 79,212 92,252',
  'M92,252 C132,272 167,292 202,304',
  'M202,304 C187,339 167,364 142,386',
  'M52,334 C62,304 74,276 92,252',
] as const

// The "signal" paths a light pulse travels along (SMIL — declarative, cheap,
// and trivially excluded under reduced motion).
const SIGNAL_PATHS = [
  'M64,118 C69,168 79,212 92,252 C132,272 167,292 202,304',
  'M176,76 C136,81 104,88 64,118',
] as const

export function WelcomeCanvas({ className }: { className?: string }) {
  const reduced = useReducedMotionConfig()

  return (
    <svg
      className={cn('h-full w-full', className)}
      viewBox="0 0 300 460"
      preserveAspectRatio="xMidYMid slice"
      fill="none"
      aria-hidden="true"
    >
      <defs>
        <linearGradient id="onb-canvas-skylight" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="var(--primary)" stopOpacity="0.06" />
          <stop offset="45%" stopColor="var(--primary)" stopOpacity="0" />
        </linearGradient>
        <pattern
          id="onb-canvas-dots"
          width="22"
          height="22"
          patternUnits="userSpaceOnUse"
        >
          <circle cx="1" cy="1" r="1" fill="currentColor" />
        </pattern>
      </defs>

      {/* Drifting dot grid + skylight from above + ambient glow */}
      <rect
        width="300"
        height="460"
        fill="url(#onb-canvas-dots)"
        className="text-foreground"
        opacity="0.07"
      />
      <rect width="300" height="460" fill="url(#onb-canvas-skylight)" />

      {/* Ghost ring — a node yet to exist, slowly orbiting */}
      <circle
        cx="214"
        cy="120"
        r="38"
        stroke="currentColor"
        strokeWidth="1"
        strokeDasharray="3 7"
        strokeLinecap="round"
        className="text-border"
        opacity="0.45"
      >
        {!reduced && (
          <animateTransform
            attributeName="transform"
            type="rotate"
            from="0 214 120"
            to="360 214 120"
            dur="80s"
            repeatCount="indefinite"
          />
        )}
      </circle>

      {/* Edges draw themselves on mount */}
      {EDGES.map((d, i) => (
        <motion.path
          key={d}
          d={d}
          stroke="currentColor"
          strokeWidth="1"
          className="text-border"
          opacity="0.8"
          initial={reduced ? { pathLength: 1 } : { pathLength: 0 }}
          animate={{ pathLength: 1 }}
          transition={{ duration: 0.9, delay: 0.2 + i * 0.14, ease: EASE }}
        />
      ))}

      {/* Node constellation — halos breathe slowly, cores stay crisp */}
      {NODES.map((node, i) => (
        <g key={node.id}>
          <motion.circle
            cx={node.x}
            cy={node.y}
            r={node.r + 6}
            fill={node.hex}
            initial={{ opacity: reduced ? 0.14 : 0 }}
            animate={
              reduced
                ? { opacity: 0.14 }
                : { opacity: [0.08, 0.22, 0.08] }
            }
            transition={
              reduced
                ? { duration: 0 }
                : {
                    duration: 6,
                    delay: 0.8 + i * 0.9,
                    repeat: Infinity,
                    ease: 'easeInOut',
                  }
            }
          />
          <motion.circle
            cx={node.x}
            cy={node.y}
            r={node.r}
            fill={node.hex}
            initial={reduced ? { opacity: 0.9 } : { opacity: 0, scale: 0.6 }}
            animate={{ opacity: 0.9, scale: 1 }}
            transition={{ duration: 0.4, delay: 0.5 + i * 0.12, ease: EASE }}
            style={{ transformOrigin: `${node.x}px ${node.y}px` }}
          />
          {/* Specular micro-highlight — the node reads as a lit bead */}
          <motion.circle
            cx={node.x - node.r * 0.35}
            cy={node.y - node.r * 0.4}
            r={node.r * 0.32}
            fill="white"
            initial={{ opacity: reduced ? 0.45 : 0 }}
            animate={{ opacity: 0.45 }}
            transition={{ duration: 0.4, delay: 0.6 + i * 0.12, ease: EASE }}
          />
        </g>
      ))}

      {/* Signals travel the graph — omitted entirely under reduced motion */}
      {!reduced &&
        SIGNAL_PATHS.map((path, i) => (
          <circle key={path} r="2" fill="var(--primary)" opacity="0.85">
            <animateMotion
              dur={`${7 + i * 2.5}s`}
              begin={`${1.6 + i * 2.2}s`}
              repeatCount="indefinite"
              path={path}
            />
          </circle>
        ))}
    </svg>
  )
}
