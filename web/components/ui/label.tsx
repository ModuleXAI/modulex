"use client"

import * as React from "react"
import * as LabelPrimitive from "@radix-ui/react-label"
import { cva, type VariantProps } from "class-variance-authority"

import { cn } from "@/lib/utils/index"

const labelVariants = cva(
  // Sharp §5.5: xs-medium tier-1 with 4px x-pad; disabled via the single
  // convention (tier-3 text) instead of opacity.
  "text-xs font-medium text-foreground px-1 peer-disabled:pointer-events-none peer-disabled:text-(--text-tier-3)"
)

const Label = React.forwardRef<
  React.ElementRef<typeof LabelPrimitive.Root>,
  React.ComponentPropsWithoutRef<typeof LabelPrimitive.Root> &
    VariantProps<typeof labelVariants>
>(({ className, ...props }, ref) => (
  <LabelPrimitive.Root
    ref={ref}
    className={cn(labelVariants(), className)}
    {...props}
  />
))
Label.displayName = LabelPrimitive.Root.displayName

export { Label }
