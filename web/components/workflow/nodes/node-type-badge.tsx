"use client";

import { cn } from "@/lib/utils";
import { getNodeTypeMeta } from "@/lib/workflow/node-type-meta";
import { nodeFamilyVars } from "@/lib/node-colors";

interface NodeTypeBadgeProps {
  type?: string | null;
  // Selection flips the badge to the interactive blue (llm_node_config_tab).
  selected?: boolean;
  compact?: boolean;
  className?: string;
}

// Detached family-badge pill floating above the node card (Figma replace-panel
// frames, ÷1.5): rounded-full, flush with the card's left edge, ~8px above the
// card top. The family disc is shown in BOTH themes — white glyph in light,
// badge-bg-colored glyph in dark.
export function NodeTypeBadge({ type, selected, compact, className }: NodeTypeBadgeProps) {
  const meta = getNodeTypeMeta(type);
  // Every canvas badge is family-colored (owner ruling 2026-07-18): the
  // logic family was re-derived chromatic so no type reads neutral here.
  const colors = nodeFamilyVars[meta.family];
  const BadgeIcon = meta.badgeIcon;
  const bg = selected ? "var(--selected-badge-bg)" : colors.bg;
  const fg = selected ? "var(--selected-badge-fg)" : colors.fg;
  const disc = selected ? "var(--selected-badge-fg)" : colors.disc;

  return (
    <div
      aria-hidden="true"
      className={cn(
        "pointer-events-none absolute left-0 z-0 flex items-center justify-center gap-1 rounded-full font-medium leading-none",
        compact ? "h-[18px] min-w-[64px] px-1.5 text-[10px]" : "h-[21px] min-w-[79px] px-2 text-[11px]",
        className
      )}
      style={{ bottom: "calc(100% + 8px)", backgroundColor: bg, color: fg }}
    >
      <span
        className="flex h-[11px] w-[11px] shrink-0 items-center justify-center rounded-full"
        style={{ backgroundColor: disc }}
      >
        <BadgeIcon size={7} strokeWidth={2.5} className="text-white dark:hidden" />
        <BadgeIcon size={7} strokeWidth={2.5} className="hidden dark:block" style={{ color: bg }} />
      </span>
      <span>{meta.label}</span>
    </div>
  );
}
