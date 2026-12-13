import * as React from "react"
import { cn } from "@/lib/utils"

export interface BackButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  onBack?: () => void
}

const BackButton = React.forwardRef<HTMLButtonElement, BackButtonProps>(
  ({ className, onBack, onClick, ...props }, ref) => {
    const handleClick = (e: React.MouseEvent<HTMLButtonElement>) => {
      if (onClick) {
        onClick(e)
      } else if (onBack) {
        onBack()
      }
    }

    return (
      <button
        ref={ref}
        onClick={handleClick}
        className={cn(
          "size-8 rounded-md relative before:inside-border before:border-fill-2",
          "hover:bg-fill-3 focus:outline-none focus-visible:shadow-focus",
          "transition-colors flex items-center justify-center shrink-0",
          className
        )}
        aria-label="Back"
        data-testid="back-button"
        {...props}
      >
        <span className="inline-block rotate-180 select-none text-muted-foreground text-lg leading-none">
          ›
        </span>
      </button>
    )
  }
)

BackButton.displayName = "BackButton"

export { BackButton }
