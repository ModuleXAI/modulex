'use client'

import { Button } from '@/components/ui/button'
import { WorkflowShowcase } from '@/components/onboarding/workflow-showcase'
import {
  ONBOARDING_SEGMENTS,
  SHOWCASE_SCRIPTS,
  type SegmentId,
} from '@/components/onboarding/onboarding-config'
import { StepHeader } from './step-header'

export function ShowcaseStep({
  segment,
  onContinue,
}: {
  segment: SegmentId | null
  onContinue: () => void
}) {
  const label = segment
    ? ONBOARDING_SEGMENTS.find((s) => s.id === segment)?.label
    : null
  return (
    <div className="flex flex-1 flex-col justify-center gap-3">
      <StepHeader
        title="Describe it. ModuleX builds it."
        description={
          label
            ? `Here's a ${label} automation assembling itself`
            : "Here's an automation assembling itself"
        }
      />

      <WorkflowShowcase script={SHOWCASE_SCRIPTS[segment ?? 'default']} />

      <div className="flex justify-end">
        <Button size="sm" onClick={onContinue}>
          Continue
        </Button>
      </div>
    </div>
  )
}
