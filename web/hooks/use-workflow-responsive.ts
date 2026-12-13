'use client'

import { useState, useEffect } from 'react'

export type WorkflowViewport = 'mobile' | 'tablet' | 'desktop'

interface WorkflowResponsiveState {
  viewport: WorkflowViewport
  isMobile: boolean
  isTablet: boolean
  isDesktop: boolean
  useHoverSidebar: boolean
}

const MOBILE_BREAKPOINT = 768
const TABLET_BREAKPOINT = 1024

export function useWorkflowResponsive(): WorkflowResponsiveState {
  // Default to desktop (hover enabled) for SSR and initial render
  const [state, setState] = useState<WorkflowResponsiveState>({
    viewport: 'desktop',
    isMobile: false,
    isTablet: false,
    isDesktop: true,
    useHoverSidebar: true,
  })

  useEffect(() => {
    const checkViewport = () => {
      const width = window.innerWidth
      const isMobile = width < MOBILE_BREAKPOINT
      const isTablet = width >= MOBILE_BREAKPOINT && width <= TABLET_BREAKPOINT
      const isDesktop = width > TABLET_BREAKPOINT

      const viewport: WorkflowViewport = isMobile ? 'mobile' : isTablet ? 'tablet' : 'desktop'

      setState({
        viewport,
        isMobile,
        isTablet,
        isDesktop,
        useHoverSidebar: isDesktop,
      })
    }

    // Check immediately
    checkViewport()

    // Listen for resize
    window.addEventListener('resize', checkViewport)
    return () => window.removeEventListener('resize', checkViewport)
  }, [])

  return state
}
