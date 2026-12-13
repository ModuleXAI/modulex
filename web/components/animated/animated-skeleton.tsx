/**
 * AnimatedSkeleton Component
 * Skeleton loader with shimmer effect and smooth morphing to content
 */

'use client'

import { motion } from 'motion/react'
import { ReactNode } from 'react'
import { cn } from '@/lib/utils'
import { useReducedMotion } from '@/lib/hooks/use-reduced-motion'

interface AnimatedSkeletonProps {
  /** Whether to show loading skeleton or actual content */
  isLoading: boolean
  /** Actual content to display when loaded */
  children: ReactNode
  /** Skeleton height (default: h-4) */
  height?: string
  /** Skeleton width (default: w-full) */
  width?: string
  /** Custom className for skeleton */
  className?: string
  /** Unique layout ID for smooth morphing */
  layoutId?: string
}

export function AnimatedSkeleton({
  isLoading,
  children,
  height = 'h-4',
  width = 'w-full',
  className,
  layoutId
}: AnimatedSkeletonProps) {
  const prefersReducedMotion = useReducedMotion()

  if (isLoading) {
    return (
      <motion.div
        layoutId={layoutId}
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        exit={{ opacity: 0 }}
        className={cn(
          'rounded-lg bg-fill-2 border border-fill-2',
          height,
          width,
          !prefersReducedMotion && 'motion-safe:animate-shimmer',
          className
        )}
        style={{
          backgroundImage: prefersReducedMotion
            ? undefined
            : 'linear-gradient(90deg, transparent 0%, color-mix(in oklab, var(--foreground) 8%, transparent) 50%, transparent 100%)',
          backgroundSize: prefersReducedMotion ? undefined : '200% 100%'
        }}
      />
    )
  }

  return (
    <motion.div
      layoutId={layoutId}
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      transition={{
        duration: prefersReducedMotion ? 0 : 0.15,
        ease: 'easeInOut'
      }}
    >
      {children}
    </motion.div>
  )
}

/**
 * SkeletonCard Component
 * Pre-configured skeleton for card layouts
 */
export function SkeletonCard({ className }: { className?: string }) {
  return (
    <div className={cn('space-y-3 p-6 rounded-lg border border-fill-2 bg-fill-2', className)}>
      <div className="motion-safe:animate-shimmer h-12 w-12 rounded-lg bg-fill-2 border border-fill-2" />
      <div className="space-y-2">
        <div className="motion-safe:animate-shimmer h-4 w-3/4 rounded-lg bg-fill-2 border border-fill-2" />
        <div className="motion-safe:animate-shimmer h-3 w-full rounded-lg bg-fill-2 border border-fill-2" />
        <div className="motion-safe:animate-shimmer h-3 w-5/6 rounded-lg bg-fill-2 border border-fill-2" />
      </div>
      <div className="flex gap-2 pt-2">
        <div className="motion-safe:animate-shimmer h-6 w-16 rounded-lg bg-fill-2 border border-fill-2" />
        <div className="motion-safe:animate-shimmer h-6 w-20 rounded-lg bg-fill-2 border border-fill-2" />
      </div>
    </div>
  )
}

/**
 * SkeletonTable Component
 * Pre-configured skeleton for table layouts with modern aesthetic
 */
export function SkeletonTable({
  rows = 5,
  columns = 4
}: {
  rows?: number
  columns?: number
}) {
  return (
    <div className="w-full">
      {/* Header */}
      <div className="flex gap-4 pb-3 border-b border-fill-2">
        {Array.from({ length: columns }).map((_, i) => (
          <div
            key={i}
            className={cn(
              "motion-safe:animate-shimmer h-5 rounded-lg bg-fill-2 border border-fill-2",
              i === 0 ? "w-10" : "flex-1"
            )}
            style={{
              backgroundImage: 'linear-gradient(90deg, transparent 0%, color-mix(in oklab, var(--foreground) 8%, transparent) 50%, transparent 100%)',
              backgroundSize: '200% 100%'
            }}
          />
        ))}
      </div>

      {/* Rows */}
      <div className="space-y-0">
        {Array.from({ length: rows }).map((_, i) => (
          <div
            key={i}
            className="flex gap-4 py-4 border-b border-fill-2 last:border-b-0"
          >
            {Array.from({ length: columns }).map((_, j) => (
              <div
                key={j}
                className={cn(
                  "motion-safe:animate-shimmer rounded-lg bg-fill-2 border border-fill-2",
                  j === 0 ? "w-10 h-5" : "flex-1 h-4"
                )}
                style={{
                  backgroundImage: 'linear-gradient(90deg, transparent 0%, color-mix(in oklab, var(--foreground) 8%, transparent) 50%, transparent 100%)',
                  backgroundSize: '200% 100%',
                  animationDelay: `${i * 30 + j * 15}ms`
                }}
              />
            ))}
          </div>
        ))}
      </div>
    </div>
  )
}

/**
 * SkeletonText Component
 * Simple text skeleton with customizable lines
 */
export function SkeletonText({ lines = 3 }: { lines?: number }) {
  return (
    <div className="space-y-2">
      {Array.from({ length: lines }).map((_, i) => (
        <div
          key={i}
          className="motion-safe:animate-shimmer h-4 rounded-lg bg-fill-2 border border-fill-2"
          style={{ width: i === lines - 1 ? '80%' : '100%' }}
        />
      ))}
    </div>
  )
}
