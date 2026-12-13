import * as React from "react"

import { cn } from "@/lib/utils/index"

const Input = React.forwardRef<HTMLInputElement, React.ComponentProps<"input">>(
  ({ className, type, ...props }, ref) => {
    return (
      <input
        type={type}
        className={cn(
          // Sharp field grammar (§5.3): fill-3 surface + border ladder
          // rest fill-3 → hover fill-2 → focus tier-3; error is the
          // terminal rung (trailing ! so it survives focus — the spec's
          // Input bug is error losing to focus, not reproduced here).
          // text-base on mobile prevents iOS focus-zoom; md drops to 14px.
          "flex w-full rounded-lg border border-fill-3 bg-fill-3 px-2 py-[5px] text-base text-foreground caret-primary outline-hidden transition-colors file:border-0 file:bg-transparent file:text-sm file:font-medium file:text-foreground placeholder:text-(--text-tier-3) hover:border-fill-2 focus-visible:border-(--border-strong) aria-invalid:border-destructive! disabled:text-(--text-tier-3) disabled:pointer-events-none md:text-sm",
          className
        )}
        ref={ref}
        {...props}
      />
    )
  }
)
Input.displayName = "Input"

export { Input }
