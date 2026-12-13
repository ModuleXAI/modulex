'use client'

import { useState } from 'react'
import { cn } from '@/lib/utils'

/**
 * Theme-aware decorative art for the onboarding surfaces (the welcome/starter
 * art rails and the plan-card headers). Renders a light and a dark image,
 * toggled by the `.dark` class — no theme hook, no hydration flash. If the
 * visible image fails to load (before the assets are dropped into
 * `/public/onboarding`, or on a real error) it falls back to the generative
 * SVG `fallback`, so the flow is never broken while the art is still being
 * produced. Decorative → hidden from the a11y tree.
 *
 * The caller sizes the wrapper (the art rails are absolutely positioned; the
 * plan header is a fixed-height box); the images fill it with object-cover.
 *
 * NOTE: a bare <img> (not next/image) is intentional for now — plain-element
 * `onError` fires reliably on a 404, which is what drives the fallback while
 * assets are missing (next/image's onError does not). Migrate to next/image
 * once the final assets/format are chosen.
 */
export function OnboardingArt({
  light,
  dark,
  imageClassName,
  fallback,
}: {
  /** Public path, e.g. "/onboarding/welcome-light.png". */
  light: string
  dark: string
  imageClassName?: string
    /** Generative SVG shown until the assets exist / on load error. */
  fallback: React.ReactNode
}) {
  const [failed, setFailed] = useState(false)
  if (failed) return <>{fallback}</>

  return (
    <div aria-hidden="true" className="relative h-full w-full">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src={light}
        alt=""
        onError={() => setFailed(true)}
        className={cn(
          'h-full w-full object-cover object-[10%_65%] dark:hidden',
          imageClassName
        )}
      />
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src={dark}
        alt=""
        onError={() => setFailed(true)}
        className={cn(
          'hidden h-full w-full object-cover object-[10%_65%] dark:block',
          imageClassName
        )}
      />
    </div>
  )
}
