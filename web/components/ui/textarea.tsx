import * as React from "react"

import { cn } from "@/lib/utils/index"

const Textarea = React.forwardRef<
  HTMLTextAreaElement,
  React.ComponentProps<"textarea">
>(({ className, ...props }, ref) => {
  return (
    <textarea
      className={cn(
        // Sharp field grammar (§5.4): min-h 72px, 8×6px padding, r-10,
        // same border ladder as Input; ARIA error is the terminal rung.
        "block min-h-[72px] w-full resize-y rounded-lg border border-fill-3 bg-fill-3 px-2 py-1.5 text-base caret-primary outline-hidden transition-colors placeholder:text-(--text-tier-3) hover:border-fill-2 focus-visible:border-(--border-strong) aria-invalid:border-destructive! disabled:text-(--text-tier-3) disabled:pointer-events-none md:text-sm",
        className
      )}
      ref={ref}
      {...props}
    />
  )
})
Textarea.displayName = "Textarea"

export { Textarea }
