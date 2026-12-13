'use client'

import { useEffect, useState } from 'react'
import { Button } from '@/components/ui/button'
import { ToolLogo } from '@/components/ui/tool-logo'
import { OptionCardGroup } from '@/components/onboarding/option-card-group'
import { OnboardingArt } from '@/components/onboarding/onboarding-art'
import { StarterCanvas } from '@/components/onboarding/starter-canvas'
import { startersForSegment, type SegmentId } from '@/components/onboarding/onboarding-config'
import type { AssistantStarter } from '@/components/assistant/assistant-starters'
import { StepHeader } from './step-header'

export function StarterStep({
  segment,
  onStarter,
}: {
  segment: SegmentId | null
  /** null = "I'll write my own" (composer just gets focus at handoff). */
  onStarter: (starter: { slug: string; text: string } | null) => void
}) {
  // Resolved post-mount only: the null-segment fallback shuffles with
  // Math.random, which would desync hydration if run during render.
  const [starters, setStarters] = useState<AssistantStarter[]>([])
  useEffect(() => {
    setStarters(startersForSegment(segment))
  }, [segment])

  return (
    <div className="relative flex flex-1 flex-col justify-center">
      {/* Art rail — welcome's split, mirrored: flush to the panel's
          right/bottom edges, fading toward the content column. */}
      <div
        aria-hidden="true"
        className="absolute -bottom-5 -right-6 -top-2 hidden w-[calc(38%+1.5rem)] sm:block"
        style={{
          maskImage: 'linear-gradient(to left, black 72%, transparent 100%)',
          WebkitMaskImage:
            'linear-gradient(to left, black 72%, transparent 100%)',
        }}
      >
        <OnboardingArt
          light="/onboarding/starter-light.png"
          dark="/onboarding/starter-dark.png"
          fallback={<StarterCanvas />}
        />
      </div>

      <div className="flex flex-col gap-4 sm:min-h-[404px] sm:pr-[calc(38%+1.5rem)]">
        <StepHeader
          title="Pick your first automation"
          description="We'll set it up in the composer — you just press send"
        />

        {/* Height reserved so the fade-in doesn't shift the footer. */}
        <div className="min-h-[176px]">
          {starters.length > 0 && (
            <OptionCardGroup<string>
              ariaLabel="Pick your first automation"
              columns={1}
              onSelect={(slug) => {
                const starter = starters.find((s) => s.slug === slug)
                if (starter) onStarter({ slug: starter.slug, text: starter.text })
              }}
              options={starters.map((starter) => ({
                value: starter.slug,
                render: (
                  <>
                    <span className="flex size-8 shrink-0 items-center justify-center rounded-md border border-fill-2 bg-fill-3">
                      <ToolLogo
                        toolName={starter.slug}
                        logo={starter.logo}
                        size="xs"
                      />
                    </span>
                    <span className="min-w-0 self-center text-sm leading-snug text-foreground">
                      {starter.text}
                    </span>
                  </>
                ),
              }))}
            />
          )}
        </div>

        <div className="mt-auto flex justify-center sm:justify-start">
          <Button
            variant="ghost"
            size="sm"
            className="text-muted-foreground"
            onClick={() => onStarter(null)}
          >
            Skip
          </Button>
        </div>
      </div>
    </div>
  )
}
