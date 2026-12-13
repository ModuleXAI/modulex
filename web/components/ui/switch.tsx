"use client"

import * as React from "react"
import * as SwitchPrimitive from "@radix-ui/react-switch"

import { cn } from "@/lib/utils"

function Switch({
  className,
  ...props
}: React.ComponentProps<typeof SwitchPrimitive.Root>) {
  return (
    <SwitchPrimitive.Root
      data-slot="switch"
      className={cn(
        // Sharp §5.14: 24×16 pill, fill-1 hairline; on = accent, off =
        // fill-1 (theme-inverted ink — the dark: forks are obsolete).
        "peer relative inline-flex h-4 w-6 shrink-0 items-center rounded-full before:inside-border before:border-fill-1 transition-colors outline-hidden focus:outline-none focus-visible:shadow-focus disabled:pointer-events-none data-[state=checked]:bg-primary data-[state=unchecked]:bg-fill-1",
        className
      )}
      {...props}
    >
      <SwitchPrimitive.Thumb
        data-slot="switch-thumb"
        className={cn(
          // white/0.85 thumb in both themes (the one --text-on-accent fill);
          // travel 2px → 10px per spec
          "pointer-events-none block size-3 rounded-full bg-on-accent transition-transform data-[state=checked]:translate-x-[10px] data-[state=unchecked]:translate-x-[2px]"
        )}
      />
    </SwitchPrimitive.Root>
  )
}

export { Switch }
