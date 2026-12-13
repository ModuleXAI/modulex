'use client'

import { motion } from 'motion/react'
import { EASE } from './luminance'

/**
 * Closing cinematic — the bookend to <WelcomeOverture>. Plays full-screen on
 * the same themed cover (not inside the dialog panel), so the flow opens and
 * closes on a clean intro/outro screen. Just the line — resolving with the
 * overture's vertical glyph sheen — then a hold, then the whole thing recedes
 * (AnimatePresence exit) as the overlay dissolves into the live app. The
 * heading carries the accessible completion message.
 */
export function WorkspaceReady({
  hasStarter,
  instant = false,
}: {
  hasStarter: boolean
  /** Composed final frame, no timeline — the static preview fallback. */
  instant?: boolean
}) {
  const words = 'Your workspace is ready'.split(' ')

  return (
    <motion.div
      className="flex select-none flex-col items-center gap-4 px-6 text-center"
      // Dive into the app: the line rushes forward (scale up) and blurs past
      // as the cover dissolves and the live app sharpens behind it.
      exit={{
        opacity: 0,
        scale: 1.12,
        filter: 'blur(10px)',
        transition: { duration: 0.55, ease: EASE },
      }}
    >
      {/* Same luminous type as the overture: a vertical sheen clipped per word
          (parent clip-text breaks in Safari when children transform). */}
      <h2
        id="onboarding-step-title"
        tabIndex={-1}
        className="text-4xl font-semibold tracking-tight outline-none sm:text-5xl"
      >
        {words.map((word, i) => (
          <motion.span
            key={`${word}-${i}`}
            className="inline-block whitespace-pre bg-gradient-to-b from-foreground to-foreground/70 bg-clip-text text-transparent"
            initial={instant ? false : { opacity: 0, y: 16, filter: 'blur(4px)' }}
            animate={{ opacity: 1, y: 0, filter: 'blur(0px)' }}
            transition={{ duration: 0.5, delay: 0.35 + i * 0.1, ease: EASE }}
          >
            {word}
            {i < words.length - 1 ? ' ' : ''}
          </motion.span>
        ))}
      </h2>

      {hasStarter && (
        <motion.p
          className="text-sm text-muted-foreground"
          initial={instant ? false : { opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.4, delay: 1.05, ease: EASE }}
        >
          Your first prompt is waiting in the composer
        </motion.p>
      )}
    </motion.div>
  )
}
