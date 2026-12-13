'use client'

import { useMemo } from 'react'
import { Button } from '@/components/ui/button'
import { IntegrationConstellation } from '@/components/onboarding/integration-constellation'
import {
  integrationsForSegment,
  type SegmentId,
} from '@/components/onboarding/onboarding-config'
import { StepHeader } from './step-header'

export function IntegrationsStep({
  segment,
  onContinue,
}: {
  segment: SegmentId | null
  onContinue: () => void
}) {
  const integrations = useMemo(
    () => integrationsForSegment(segment),
    [segment]
  )
  const named = integrations.slice(0, 3).map((i) => i.name)

  return (
    <div className="flex flex-1 flex-col justify-center gap-3">
      <StepHeader
        title="Connect the tools you already use"
        description={
          named.length === 3
            ? `${named[0]}, ${named[1]}, ${named[2]} and dozens more are one click away`
            : 'Dozens of integrations are one click away'
        }
      />

      <IntegrationConstellation integrations={integrations} />

      <div className="flex justify-end">
        <Button size="sm" onClick={onContinue}>
          Continue
        </Button>
      </div>
    </div>
  )
}
