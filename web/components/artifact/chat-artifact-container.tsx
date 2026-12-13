// Modified for the self-hosted version of ModuleX.
'use client'

import {
  ResizableHandle,
  ResizablePanel,
  ResizablePanelGroup
} from '@/components/ui/resizable'
import { useVisulex } from '@/components/visulex/visulex-context'
import { VisulexPanel } from '@/components/visulex/visulex-panel'
import { useMediaQuery } from '@/lib/hooks/use-media-query'
import { cn } from '@/lib/utils'
import dynamic from 'next/dynamic'
import { usePathname } from 'next/navigation'
import * as React from 'react'
import { useEffect, useRef, useState } from 'react'
import { useArtifact } from './artifact-context'

// The inspector tree pulls react-markdown/remark-gfm + motion; loading it
// dynamically keeps that weight out of every route — the chunk only downloads
// the first time the artifact actually opens (state.isOpen gate below).
const InspectorPanel = dynamic(
  () =>
    import('@/components/inspector/inspector-panel').then(
      m => m.InspectorPanel
    ),
  { ssr: false }
)
const InspectorDrawer = dynamic(
  () =>
    import('@/components/inspector/inspector-drawer').then(
      m => m.InspectorDrawer
    ),
  { ssr: false }
)
export function ChatArtifactContainer({
  children
}: {
  children: React.ReactNode
}) {
  const { state, close } = useArtifact()
  const { state: visulexState } = useVisulex()
  const isMobile = useMediaQuery('(max-width: 767px)') // Below md breakpoint
  const [renderPanel, setRenderPanel] = useState(state.isOpen)
  // Latches true on first open and stays true so the drawer keeps its close
  // animation; until then the dynamic inspector chunk is never requested.
  const [inspectorEverOpened, setInspectorEverOpened] = useState(state.isOpen)
  const pathname = usePathname()
  const prevPathnameRef = useRef(pathname)

  useEffect(() => {
    if (state.isOpen) {
      setRenderPanel(true)
      setInspectorEverOpened(true)
    } else {
      setRenderPanel(false)
    }
  }, [state.isOpen])

  // Close artifact when route changes
  useEffect(() => {
    if (prevPathnameRef.current !== pathname && state.isOpen) {
      close()
    }
    prevPathnameRef.current = pathname
  }, [pathname, state.isOpen, close])

  // Close artifact when organization changes
  useEffect(() => {
    const handleOrgChange = () => {
      if (state.isOpen) {
        close()
      }
    }

    window.addEventListener('organization-changed', handleOrgChange as EventListener)
    return () => window.removeEventListener('organization-changed', handleOrgChange as EventListener)
  }, [state.isOpen, close])

  const shouldShowVisulexPanel = visulexState.schema && visulexState.isOpen

  return (
    // min-w-0: as <main>'s flex item this wrapper's automatic minimum would
    // otherwise inflate to the widest descendant's intrinsic width (wide
    // analytics/logs tables), pinning every screen inside it.
    <div className="flex-1 min-w-0 min-h-0 h-full flex">
      {/* Sidebar trigger is now handled in the Header */}
      {/* Desktop: Resizable panels (Do not render on mobile) */}
      {!isMobile && (
        <ResizablePanelGroup
          direction="horizontal"
          className="flex flex-1 min-w-0 h-full" // Responsive classes removed
        >
          <ResizablePanel
            className={cn(
              'min-w-0',
              (state.isOpen || shouldShowVisulexPanel) && 'transition-[flex-basis] duration-200 ease-out'
            )}
          >
            {children}
          </ResizablePanel>

          {/* Show Visulex standalone when artifact is closed */}
          {!renderPanel && shouldShowVisulexPanel && (
            <>
              <ResizableHandle />
              <ResizablePanel
                className={cn('overflow-y-auto flex flex-col', {
                  'animate-slide-in-right': shouldShowVisulexPanel
                })}
                maxSize={65}
                minSize={38}
                defaultSize={52}
              >
                <VisulexPanel />
              </ResizablePanel>
            </>
          )}

          {/* Show both Visulex and Artifact when artifact is open */}
          {renderPanel && (
            <>
              <ResizableHandle className="z-10" />
              <ResizablePanel
                className={cn('overflow-y-auto flex flex-col relative z-20', {
                  'animate-slide-in-right': state.isOpen
                })}
                maxSize={65}
                minSize={38}
                defaultSize={52}
              >
                {/* Visulex Panel - Above artifact when open */}
                {shouldShowVisulexPanel && (
                  <VisulexPanel />
                )}

                {/* Artifact Panel - Takes remaining space */}
                <div className="flex-1 min-h-0 overflow-hidden relative">
                  <InspectorPanel />
                </div>
              </ResizablePanel>
            </>
          )}
        </ResizablePanelGroup>
      )}

      {/* Mobile: full-width chat + drawer (Do not render on desktop) */}
      {isMobile && (
        <div className="flex-1 h-full relative">
          {' '}
          {/* Responsive classes removed */}
          {children}

          {/* Visulex for mobile - floating overlay */}
          {shouldShowVisulexPanel && (
            <div className="absolute top-0 left-0 right-0 z-50">
              <VisulexPanel />
            </div>
          )}

          {/* ArtifactDrawer checks isMobile internally, no double check needed */}
          {inspectorEverOpened && <InspectorDrawer />}
        </div>
      )}
    </div>
  )
}
