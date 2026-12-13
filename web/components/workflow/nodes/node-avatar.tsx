"use client";

import { cn } from "@/lib/utils";
import { ToolLogo } from "@/components/ui/tool-logo";
import type { LucideIcon } from "lucide-react";

interface NodeAvatarProps {
  icon: LucideIcon;
  label: string;
  // Iconify logo string (integration / provider / vector store). When absent
  // the node-type icon is shown instead, in foreground ink.
  logo?: string | null;
  compact?: boolean;
  className?: string;
}

// The header identity mark: a bare integration/provider logo (no chip box —
// per the sampled node grammar, the brand mark sits directly on the card).
// Logic nodes and unconfigured integration nodes show the node-type icon in
// foreground ink; family color lives only in the type badge.
export function NodeAvatar({ icon: Icon, label, logo, compact, className }: NodeAvatarProps) {
  // 55px mark ÷3.857 → 14.26 @280; walked 16 → 18 (QA 2026-07-16) → 20 → 22
  // (QA 2026-07-19) so the provider mark reads more prominent beside the
  // 12px title (header row centers it; 22px still sits inside the card's
  // header band). Compact follows one step behind.
  const dim = compact ? 18 : 22;
  return (
    <span
      aria-hidden="true"
      className={cn("flex shrink-0 items-center justify-center text-foreground", className)}
      style={{ width: dim, height: dim }}
    >
      {logo ? (
        <ToolLogo toolName={label} logo={logo} alt={label} customSize={dim} />
      ) : (
        <Icon size={compact ? 10 : 12} strokeWidth={1.5} />
      )}
    </span>
  );
}
