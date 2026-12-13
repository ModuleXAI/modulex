import { WorkflowSidebar } from '@/components/sidebar/workflow-sidebar'
import { BuilderPrefetch } from '@/components/shell/builder-prefetch'
import { CanvasListSeed } from '@/components/shell/canvas-list-seed'
import { ContentScreen } from '@/components/shell/content-screen'
import { SectionShell } from '@/components/shell/section-shell'

/**
 * Canvas section — 240px transparent workflow-list panel + tier-3 content
 * screen framing the canvas. The screen only FRAMES the canvas (6px clip,
 * hairline, shadow): the canvas paints its own kept-domain surface over the
 * full area, so canvas/node/ramp visuals are untouched by the shell. Corner
 * ruling 2026-07-18 (v2): the canvas is square along its TOP edge and
 * carries its own 8px BOTTOM arc (see ai-elements/canvas.tsx), so the
 * screen keeps its stock rounding — its 6px bottom clip closes outside the
 * canvas's arc.
 */
export default function WorkflowBuilderLayout({
  children
}: {
  children: React.ReactNode
}) {
  return (
    <>
      <BuilderPrefetch />
      <CanvasListSeed />
      <SectionShell panel={<WorkflowSidebar />}>
        <ContentScreen>{children}</ContentScreen>
      </SectionShell>
    </>
  )
}
