'use client'

import * as React from 'react'
import * as SliderPrimitive from '@radix-ui/react-slider'

import { cn } from '@/lib/utils'

const Slider = React.forwardRef<
  React.ElementRef<typeof SliderPrimitive.Root>,
  React.ComponentPropsWithoutRef<typeof SliderPrimitive.Root>
>(({ className, ...props }, ref) => (
  <SliderPrimitive.Root
    ref={ref}
    className={cn(
      'relative flex w-full touch-none select-none items-center',
      className
    )}
    {...props}
  >
    {/* Sharp §5.15: 6px track r-2 on fill-2; filled range KEPT on accent
        (ruling #22 — the spec's own range is commented-out dead code);
        16px thumb on the floating tier with a tier-3 hairline. */}
    <SliderPrimitive.Track className="relative h-1.5 w-full grow overflow-hidden rounded-[2px] bg-fill-2">
      <SliderPrimitive.Range className="absolute h-full bg-primary" />
    </SliderPrimitive.Track>
    <SliderPrimitive.Thumb className="block h-4 w-4 rounded-full border border-(--border-strong) bg-(--bg-overlay) shadow-xs backdrop-blur-sm transition-colors focus:outline-none focus-visible:shadow-focus data-[disabled]:pointer-events-none" />
  </SliderPrimitive.Root>
))
Slider.displayName = SliderPrimitive.Root.displayName

export { Slider }
