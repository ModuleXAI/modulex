"use client";

import { memo, type ReactNode } from "react";
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible";
import { ChevronDown } from "lucide-react";
import { cn } from "@/lib/utils";
import { useWorkflowResponsive } from "@/hooks/use-workflow-responsive";

export interface SectionWrapperProps {
  title: string;
  // Flat variant is text-only (llm_node_config_tab_light shows no leading
  // icons); the card variant renders the icon as its leading glyph.
  icon?: ReactNode;
  badge?: ReactNode;
  defaultOpen?: boolean;
  children: ReactNode;
  className?: string;
  contentClassName?: string;
  disabled?: boolean;
  /**
   * `flat` (default): quiet section header, fields directly on the panel
   * surface — used by the always-open groups across all 11 inspectors.
   * `card`: bordered 10px-radius card row (36px collapsed, matching the
   * h-9 node-config dropdown standard) that tints to the section background
   * when expanded — Structured Output / Advanced anatomy.
   */
  variant?: "flat" | "card";
}

function SectionWrapperComponent({
  title,
  icon,
  badge,
  defaultOpen = true,
  children,
  className,
  contentClassName,
  disabled = false,
  variant = "flat",
}: SectionWrapperProps) {
  const { isTablet, isMobile } = useWorkflowResponsive();
  const isCompact = isTablet || isMobile;

  if (variant === "card") {
    return (
      <Collapsible defaultOpen={defaultOpen} className="group/section min-w-0">
        <div
          className={cn(
            "min-w-0 rounded-lg border border-(--field-border) bg-(--peek-bg) transition-colors",
            "group-data-[state=open]/section:bg-(--field-section-bg)",
            disabled && "opacity-60 pointer-events-none",
            className
          )}
        >
          <CollapsibleTrigger
            className="flex h-[34px] w-full cursor-pointer items-center justify-between gap-2 px-3 text-left"
          >
            <span className="flex min-w-0 items-center gap-2">
              {icon}
              <span className="truncate text-sm font-medium text-foreground">
                {title}
              </span>
              {badge}
            </span>
            <ChevronDown
              size={14}
              strokeWidth={1.5}
              className="ml-2 flex-shrink-0 text-(--peek-muted) transition-transform duration-200 group-data-[state=open]/section:rotate-180"
            />
          </CollapsibleTrigger>

          <CollapsibleContent>
            <div className={cn("min-w-0 px-3 pb-3", contentClassName)}>
              {children}
            </div>
          </CollapsibleContent>
        </div>
      </Collapsible>
    );
  }

  return (
    <Collapsible defaultOpen={defaultOpen} className="group/section min-w-0">
      <div className={cn("min-w-0", disabled && "opacity-60 pointer-events-none", className)}>
        <CollapsibleTrigger
          className={cn(
            "flex w-full cursor-pointer items-center justify-between gap-2 text-left",
            isCompact ? "py-0.5" : "py-1"
          )}
        >
          <span className="flex min-w-0 items-center gap-2">
            <span
              className={cn(
                "truncate font-medium text-foreground/70",
                isCompact ? "text-xs" : "text-sm"
              )}
            >
              {title}
            </span>
            {badge}
          </span>
          <ChevronDown
            size={14}
            strokeWidth={1.5}
            className="ml-2 flex-shrink-0 text-muted-foreground transition-transform duration-200 group-data-[state=open]/section:rotate-180"
          />
        </CollapsibleTrigger>

        <CollapsibleContent>
          <div
            className={cn(
              "relative min-w-0",
              isCompact ? "space-y-3 pb-1 pt-1.5" : "space-y-4 pb-1 pt-2",
              contentClassName
            )}
          >
            {children}
          </div>
        </CollapsibleContent>
      </div>
    </Collapsible>
  );
}

export const SectionWrapper = memo(SectionWrapperComponent);
