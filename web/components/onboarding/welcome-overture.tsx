'use client'

import { useEffect } from 'react'
import { motion } from 'motion/react'
import { EASE } from './luminance'

const AUTO_DISMISS_MS = 2600

/**
 * Cinematic one-shot welcome: logo blur-in, staggered greeting, tagline, then
 * a graceful recede (the AnimatePresence exit) into the dialog panel. Purely
 * decorative — hidden from the a11y tree (the dialog's sr-only title carries
 * the accessible name). Any key or pointer press skips straight to the dialog.
 *
 * Auto-dismiss runs on a rAF clock (not setTimeout) so a throttled/occluded
 * tab can't fire the hand-off while the text animations are frozen — both
 * freeze and resume together.
 */
export function WelcomeOverture({
  greetingName,
  onDone,
  instant = false,
}: {
  greetingName: string | null
  onDone: () => void
  /**
   * Render the composed final frame with no timeline (motion `initial={false}`)
   * and no auto-dismiss — the static fallback for contexts where the
   * choreography can't run (previews, throttled tabs).
   */
  instant?: boolean
}) {
  useEffect(() => {
    if (instant) return
    const start = performance.now()
    let frame = requestAnimationFrame(function tick(now) {
      if (now - start >= AUTO_DISMISS_MS) {
        onDone()
        return
      }
      frame = requestAnimationFrame(tick)
    })
    return () => cancelAnimationFrame(frame)
  }, [instant, onDone])

  useEffect(() => {
    const skip = () => onDone()
    window.addEventListener('pointerdown', skip)
    window.addEventListener('keydown', skip)
    return () => {
      window.removeEventListener('pointerdown', skip)
      window.removeEventListener('keydown', skip)
    }
  }, [onDone])

  const greeting = greetingName
    ? `Welcome, ${greetingName}`
    : 'Welcome to ModuleX'
  const words = greeting.split(' ')

  return (
    <motion.div
      aria-hidden="true"
      className="flex select-none flex-col items-center gap-6 px-6 text-center"
      exit={{
        opacity: 0,
        y: -14,
        scale: 1.02,
        transition: { duration: 0.3, ease: EASE },
      }}
    >
      {/* Luminous type: a vertical sheen clipped into the glyphs — white
          light in dark, deep ink in light — instead of a flat fill. The
          gradient lives on each word (it's vertical, so identical), because
          clip-text on a parent breaks in Safari when children transform. */}
      <div className="text-4xl font-semibold tracking-tight sm:text-5xl">
        {words.map((word, i) => (
          <motion.span
            key={`${word}-${i}`}
            className="inline-block whitespace-pre bg-gradient-to-b from-foreground to-foreground/70 bg-clip-text text-transparent"
            initial={instant ? false : { opacity: 0, y: 16, filter: 'blur(4px)' }}
            animate={{ opacity: 1, y: 0, filter: 'blur(0px)' }}
            transition={{ duration: 0.5, delay: 0.35 + i * 0.11, ease: EASE }}
          >
            {word}
            {i < words.length - 1 ? ' ' : ''}
          </motion.span>
        ))}
      </div>

      <motion.p
        className="text-sm text-muted-foreground"
        initial={instant ? false : { opacity: 0, y: 8 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.4, delay: 1.1, ease: EASE }}
      >
        Describe the work. Watch it run.
      </motion.p>
    </motion.div>
  )
}
