import * as React from "react"
import { cva, type VariantProps } from "class-variance-authority"

import { statusBadgeClass } from "@/lib/status-styles"
import { cn } from "@/lib/utils/index"

/**
 * Sharp badge grammar (§5.2): static chip — fill-2 surface, fill-3 hairline
 * (inside-border, layout-free), tier-2 text at the 2xs micro tier
 * (10px/12/500 — ruling #10). No hover/focus states; badges are not
 * interactive. Horizontal padding runs 6px vs the spec's 4px — our badges
 * carry words, not just counts (flagged for the visual pass).
 * Status variants keep the frozen ramp tokens (kept domain).
 */
const badgeVariants = cva(
  "relative inline-flex w-max min-w-4 items-center justify-center rounded-full px-1.5 py-0.5 text-2xs font-medium before:inside-border before:border-fill-3",
  {
    variants: {
      variant: {
        default:
          "bg-fill-2 text-(--text-secondary)",
        secondary:
          "bg-fill-2 text-(--text-secondary)",
        destructive:
          "bg-destructive text-on-accent before:border-transparent",
        outline: "bg-transparent text-foreground before:border-fill-2",
        nav:
          "bg-fill-2 text-(--text-primary)",
        kbd:
          "min-w-5 rounded-sm text-xs font-medium",
        maintenance: cn("before:border-transparent", statusBadgeClass.warning),
        deprecated:
          "bg-fill-2 text-(--text-secondary)",
        success: cn("before:border-transparent", statusBadgeClass.success),
        warning: cn("before:border-transparent", statusBadgeClass.warning),
        info: cn("before:border-transparent", statusBadgeClass.info),
        count:
          "bg-fill-2 text-(--text-secondary) tabular-nums",
      },
    },
    defaultVariants: {
      variant: "default",
    },
  }
)

export interface BadgeProps
  extends React.HTMLAttributes<HTMLDivElement>,
    VariantProps<typeof badgeVariants> {}

function Badge({ className, variant, ...props }: BadgeProps) {
  return (
    <div className={cn(badgeVariants({ variant }), className)} {...props} />
  )
}

export { Badge, badgeVariants }
