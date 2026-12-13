/**
 * AnimatedGrid Component
 * Grid container with staggered item animations
 */

'use client'

import { motion, Variants } from 'motion/react'
import { ReactNode } from 'react'
import { cn } from '@/lib/utils'
import { useReducedMotion } from '@/lib/hooks/use-reduced-motion'
import { staggerContainer, staggerItem } from '@/lib/animations/variants'

interface AnimatedGridProps {
  children: ReactNode
  /** Grid columns (responsive) */
  columns?: {
    default: number
    xs?: number
    sm?: number
    md?: number
    lg?: number
    xl?: number
    '2xl'?: number
  } | number
  /** Gap between items */
  gap?: {
    default: number
    sm?: number
    md?: number
    lg?: number
    xl?: number
  } | number
  /** Custom className */
  className?: string
  /** Delay before animation starts (in seconds) */
  delay?: number
}

export function AnimatedGrid({
  children,
  columns = { default: 1, md: 2, lg: 3 },
  gap = 6,
  className,
  delay = 0
}: AnimatedGridProps) {
  const prefersReducedMotion = useReducedMotion()

  // Handle legacy number format
  const colsConfig = typeof columns === 'number' ? { default: columns } : columns
  const gapConfig = typeof gap === 'number' ? { default: gap } : gap

  // Build grid-cols classes
  const colClasses = [
    `grid-cols-${colsConfig.default}`,
    colsConfig.xs && `xs:grid-cols-${colsConfig.xs}`,
    colsConfig.sm && `sm:grid-cols-${colsConfig.sm}`,
    colsConfig.md && `md:grid-cols-${colsConfig.md}`,
    colsConfig.lg && `lg:grid-cols-${colsConfig.lg}`,
    colsConfig.xl && `xl:grid-cols-${colsConfig.xl}`,
    colsConfig['2xl'] && `2xl:grid-cols-${colsConfig['2xl']}`,
  ].filter(Boolean).join(' ')

  // Build gap classes
  const gapClasses = [
    `gap-${gapConfig.default}`,
    gapConfig.sm && `sm:gap-${gapConfig.sm}`,
    gapConfig.md && `md:gap-${gapConfig.md}`,
    gapConfig.lg && `lg:gap-${gapConfig.lg}`,
    gapConfig.xl && `xl:gap-${gapConfig.xl}`,
  ].filter(Boolean).join(' ')

  const variants: Variants = prefersReducedMotion
    ? {
        initial: {},
        animate: {}
      }
    : {
        ...staggerContainer,
        animate: {
          transition: {
            staggerChildren: 0.05,
            delayChildren: delay
          }
        }
      }

  return (
    <motion.div
      variants={variants}
      initial="initial"
      animate="animate"
      className={cn('grid', colClasses, gapClasses, className)}
    >
      {children}
    </motion.div>
  )
}

/**
 * AnimatedGridItem Component
 * Individual grid item with entrance animation
 */
export function AnimatedGridItem({
  children,
  className,
  index
}: {
  children: ReactNode
  className?: string
  index?: number
}) {
  const prefersReducedMotion = useReducedMotion()

  const variants: Variants = prefersReducedMotion
    ? {
        initial: { opacity: 1 },
        animate: { opacity: 1 }
      }
    : staggerItem

  return (
    <motion.div variants={variants} className={className} custom={index}>
      {children}
    </motion.div>
  )
}

/**
 * AnimatedList Component
 * Simple vertical list with stagger animation
 */
export function AnimatedList({
  children,
  className,
  delay = 0
}: {
  children: ReactNode
  className?: string
  delay?: number
}) {
  const prefersReducedMotion = useReducedMotion()

  const variants: Variants = prefersReducedMotion
    ? {
        initial: {},
        animate: {}
      }
    : {
        ...staggerContainer,
        animate: {
          transition: {
            staggerChildren: 0.04,
            delayChildren: delay
          }
        }
      }

  return (
    <motion.div
      variants={variants}
      initial="initial"
      animate="animate"
      className={cn('space-y-2', className)}
    >
      {children}
    </motion.div>
  )
}

/**
 * AnimatedListItem Component
 * Individual list item with entrance animation
 */
export function AnimatedListItem({
  children,
  className
}: {
  children: ReactNode
  className?: string
}) {
  const prefersReducedMotion = useReducedMotion()

  const variants: Variants = prefersReducedMotion
    ? {
        initial: { opacity: 1 },
        animate: { opacity: 1 }
      }
    : {
        initial: {
          x: -8,
          opacity: 0
        },
        animate: {
          x: 0,
          opacity: 1,
          transition: {
            duration: 0.25,
            ease: [0.25, 0.1, 0.25, 1]
          }
        }
      }

  return (
    <motion.div variants={variants} className={className}>
      {children}
    </motion.div>
  )
}
