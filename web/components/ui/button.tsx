// Modified for the self-hosted version of ModuleX.
import * as React from "react"
import { Slot } from "@radix-ui/react-slot"
import { cva, type VariantProps } from "class-variance-authority"

import { cn } from "@/lib/utils/index"

/**
 * Sharp button grammar:
 * - filled variants (default/destructive) are STATIC — no hover/focus shift
 * - the others move one rung up the fill ladder on hover/focus/open
 * - label ladder: rest tier-2 → active tier-1 → disabled tier-3
 * - keyboard focus = two-layer shadow-focus ring; mouse focus = fill only
 */
const buttonVariants = cva(
  "relative inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-lg text-sm font-medium transition-colors focus:outline-none focus-visible:shadow-focus disabled:text-(--text-tier-3) disabled:pointer-events-none [&_svg]:pointer-events-none [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        default:
          "bg-primary text-on-accent disabled:bg-fill-2",
        destructive:
          "bg-destructive text-on-accent disabled:bg-fill-2",
        outline:
          "text-(--text-secondary) before:inside-border before:border-fill-2 hover:bg-fill-3 focus:bg-fill-3 data-[state=open]:bg-fill-3 active:text-(--text-primary)",
        secondary:
          "bg-fill-2 text-(--text-secondary) hover:bg-fill-1 focus:bg-fill-1 data-[state=open]:bg-fill-1 active:text-(--text-primary)",
        ghost:
          "text-(--text-secondary) hover:bg-fill-2 focus:bg-fill-2 data-[state=open]:bg-fill-2 active:text-(--text-primary)",
        link: "text-primary underline-offset-4 hover:underline focus-visible:underline",
        selection:
          "bg-fill-2 text-(--text-secondary) hover:bg-fill-1 focus:bg-fill-1 data-[state=open]:bg-fill-1 active:text-(--text-primary) text-xs",
      },
      size: {
        default: "h-8 px-2.5",
        sm: "h-6 rounded-sm px-2 text-xs",
        lg: "h-9 px-3",
        icon: "h-8 w-8",
        "icon-sm": "h-6 w-6 rounded-sm",
        selection: "h-7 sm:h-8 md:h-8 gap-1 sm:gap-1.5 md:gap-1.5 px-2 sm:px-2.5 md:px-2.5 has-[>svg]:px-1.5 sm:has-[>svg]:px-2 md:has-[>svg]:px-2",
      },
    },
    defaultVariants: {
      variant: "default",
      size: "default",
    },
  }
)

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {
  asChild?: boolean
}

const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, asChild = false, ...props }, ref) => {
    const Comp = asChild ? Slot : "button"
    return (
      <Comp
        className={cn(buttonVariants({ variant, size, className }))}
        ref={ref}
        {...props}
      />
    )
  }
)
Button.displayName = "Button"

export { Button, buttonVariants }
