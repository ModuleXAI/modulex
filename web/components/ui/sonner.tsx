"use client"

import { useTheme } from "next-themes"
import { X } from "lucide-react"
import { Toaster as Sonner } from "sonner"

type ToasterProps = React.ComponentProps<typeof Sonner>

const Toaster = ({ ...props }: ToasterProps) => {
  const { theme = "system" } = useTheme()

  return (
    <Sonner
      theme={theme === "light" || theme === "system" ? theme : "dark"}
      className="toaster group"
      position="bottom-right"
      expand={true}
      visibleToasts={5}
      gap={8}
      duration={3000}
      closeButton
      icons={{ close: <X size={14} strokeWidth={1.5} aria-hidden /> }}
      toastOptions={{
        closeButtonAriaLabel: "Close notification",
        classNames: {
          // Sharp §5.20: toast = tier-4 floating surface (bg-overlay is the
          // floating tier), fill-2 hairline, shadow-md, blur, r-12
          toast:
            "group toast relative group-[.toaster]:bg-(--bg-overlay) group-[.toaster]:text-foreground group-[.toaster]:border group-[.toaster]:border-fill-2 group-[.toaster]:shadow-md group-[.toaster]:backdrop-blur-2xl group-[.toaster]:rounded-xl",
          content: "group-[.toast]:pr-6",
          description: "group-[.toast]:text-muted-foreground",
          actionButton:
            "group-[.toast]:bg-fill-2 group-[.toast]:text-foreground group-[.toast]:border-transparent hover:bg-fill-1 btn-toast",
          cancelButton:
            "group-[.toast]:bg-transparent group-[.toast]:text-muted-foreground group-[.toast]:border-transparent hover:bg-fill-2 btn-toast",
          closeButton:
            "!left-auto !right-2 !top-2 !size-6 !rounded-md !border-transparent !bg-transparent !text-muted-foreground !transform-none !transition-colors !duration-fast hover:!bg-foreground/10 hover:!text-foreground focus-visible:!bg-foreground/10 focus-visible:!text-foreground focus-visible:!shadow-none [&>svg]:!size-3.5",
        },
      }}
      {...props}
    />
  )
}

export { Toaster }
