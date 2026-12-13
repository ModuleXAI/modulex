'use client'

import * as ToggleGroupPrimitive from '@radix-ui/react-toggle-group'
import * as React from 'react'

import { cn } from '@/lib/utils'

export interface SegmentedControlOption {
  value: string
  label?: React.ReactNode
  icon?: React.ReactNode
}

export interface SegmentedControlProps {
  value: string
  onValueChange: (value: string) => void
  options: SegmentedControlOption[]
  size?: 'sm' | 'default'
  className?: string
  disabled?: boolean
  'aria-label'?: string
}

export function SegmentedControl({
  value,
  onValueChange,
  options,
  size = 'default',
  className,
  disabled,
  'aria-label': ariaLabel
}: SegmentedControlProps) {
  return (
    <ToggleGroupPrimitive.Root
      type="single"
      value={value}
      disabled={disabled}
      aria-label={ariaLabel}
      onValueChange={next => {
        if (next) onValueChange(next)
      }}
      className={cn(
        // Sharp translation: track = fill-3 well; the selected chip pops
        // to the floating tier with a fill-2 hairline + shadow-xs
        'inline-flex items-center gap-0.5 rounded-lg bg-fill-3 p-0.5',
        className
      )}
    >
      {options.map(option => (
        <ToggleGroupPrimitive.Item
          key={option.value}
          value={option.value}
          className={cn(
            'inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-md border border-transparent px-2.5 text-(--text-secondary) transition-colors hover:text-(--text-primary) focus:outline-none focus-visible:shadow-focus disabled:pointer-events-none disabled:text-(--text-tier-3) data-[state=on]:border-fill-2 data-[state=on]:bg-(--bg-overlay) data-[state=on]:font-medium data-[state=on]:text-(--text-primary) data-[state=on]:shadow-xs',
            size === 'sm' ? 'h-7 text-xs' : 'h-8 text-sm'
          )}
        >
          {option.icon}
          {option.label}
        </ToggleGroupPrimitive.Item>
      ))}
    </ToggleGroupPrimitive.Root>
  )
}
