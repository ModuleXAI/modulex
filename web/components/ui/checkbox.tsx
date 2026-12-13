'use client'

import * as React from 'react'
import * as CheckboxPrimitive from '@radix-ui/react-checkbox'
import { Check } from 'lucide-react'

import { cn } from '@/lib/utils'

const Checkbox = React.forwardRef<
  React.ElementRef<typeof CheckboxPrimitive.Root>,
  React.ComponentPropsWithoutRef<typeof CheckboxPrimitive.Root>
>(({ className, ...props }, ref) => (
  <CheckboxPrimitive.Root
    ref={ref}
    className={cn(
      // Sharp §5.13: 16px r-6 box, fill-1 hairline; hover moves the border
      // to the accent (the spec's deliberate one-off); checked = accent
      // fill + white/0.85 tick; keyboard focus = two-layer ring.
      'peer relative h-4 w-4 shrink-0 rounded-sm before:inside-border before:border-fill-1 hover:before:border-primary focus:outline-none focus-visible:shadow-focus disabled:pointer-events-none data-[state=checked]:bg-primary',
      className
    )}
    {...props}
  >
    <CheckboxPrimitive.Indicator
      className={cn('flex items-center justify-center text-on-accent')}
    >
      <Check size={12} strokeWidth={2} />
    </CheckboxPrimitive.Indicator>
  </CheckboxPrimitive.Root>
))
Checkbox.displayName = CheckboxPrimitive.Root.displayName

export { Checkbox }
