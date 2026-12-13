'use client'

import { ChevronRight } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { OptionCardGroup } from '@/components/onboarding/option-card-group'
import { OnboardingArt } from '@/components/onboarding/onboarding-art'
import { WelcomeCanvas } from '@/components/onboarding/welcome-canvas'
import {
  ONBOARDING_SEGMENTS,
  type SegmentId,
} from '@/components/onboarding/onboarding-config'
import { StepHeader } from './step-header'

export function WelcomeStep({
  onSegment,
}: {
  onSegment: (segment: SegmentId | null) => void
}) {
  return (
    <div className="relative flex flex-1 flex-col justify-center">
      {/* Art rail — bleeds into the panel's left/bottom edges (negative margins
          reach into the body padding; the panel's overflow-hidden rounds it).
          Soft-faded on BOTH sides so it dissolves into the panel edge on the
          left and into the content on the right. Theme-split mask (via the
          --rail-mask var): dark fades wide, all the way out; light uses a
          narrower, gentler fade (stops at ~40% so the image stays more
          present against the white panel). Welcome-only; hidden below sm so
          the cards keep the full width. */}
      <div
        aria-hidden="true"
        className="absolute -bottom-5 -left-6 -top-2 hidden w-[calc(38%+1.5rem)] sm:block [--rail-mask:linear-gradient(to_left,transparent_0%,black_2%,black_99%,transparent_100%)] dark:[--rail-mask:linear-gradient(to_right,transparent_0%,black_28%,black_72%,transparent_100%)]"
        style={{
          maskImage: 'var(--rail-mask)',
          WebkitMaskImage: 'var(--rail-mask)',
        }}
      >
        <OnboardingArt
          light="/onboarding/welcome-light.png"
          dark="/onboarding/welcome-dark.png"
          fallback={<WelcomeCanvas />}
        />
      </div>

      <div className="flex flex-col gap-3 sm:pl-[calc(38%+1.5rem)]">
        <StepHeader
          title="Welcome to ModuleX"
          description="What do you want to automate first?"
        />

        <OptionCardGroup<SegmentId>
          ariaLabel="What do you want to automate first?"
          columns={1}
          onSelect={onSegment}
          options={ONBOARDING_SEGMENTS.map((segment) => ({
            value: segment.id,
            render: (
              <>
                <span className="flex size-9 shrink-0 items-center justify-center rounded-md border border-fill-2 bg-fill-3 text-muted-foreground transition-colors duration-fast group-hover/card:border-border group-hover/card:text-foreground">
                  <segment.icon size={17} strokeWidth={1.5} aria-hidden />
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block text-sm font-medium text-foreground">
                    {segment.label}
                  </span>
                  <span className="mt-0.5 block text-xs text-muted-foreground">
                    {segment.example}
                  </span>
                </span>
                <ChevronRight
                  aria-hidden
                  className="size-4 shrink-0 text-[var(--text-muted)] transition-transform duration-fast group-hover/card:translate-x-0.5"
                />
              </>
            ),
          }))}
        />

        <div className="mt-2 mr-4 flex justify-end-safe">
          <Button
            variant="ghost"
            size="sm"
            className="text-muted-foreground"
            onClick={() => onSegment(null)}
          >
            Skip
          </Button>
        </div>
      </div>
    </div>
  )
}
