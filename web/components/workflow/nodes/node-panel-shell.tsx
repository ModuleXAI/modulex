"use client";

import { useEffect, useRef, type ReactNode } from "react";

export const NODE_PANEL_WIDTH = 313;

interface NodePanelShellProps {
  // Screen coordinates to anchor the floating panel near.
  x: number;
  y: number;
  title: string;
  headerRight?: ReactNode;
  approxHeight?: number;
  onClose: () => void;
  children: ReactNode;
}

// Floating panel chrome shared by the add-node / replace / add-elements
// surfaces (Figma canvas-replace-panel frames 1:3107 / 1:3212): a soft shell
// with a title row and a flush full-width content card — top border + top
// radius only, bottom corners clipped by the shell's own radius. Supersedes
// the earlier inset-card recipe per the approved node-redesign extraction.
export function NodePanelShell({
  x,
  y,
  title,
  headerRight,
  approxHeight = 466,
  onClose,
  children,
}: NodePanelShellProps) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        onClose();
      }
    };
    const onPointerDown = (e: PointerEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) onClose();
    };
    document.addEventListener("keydown", onKey, true);
    document.addEventListener("pointerdown", onPointerDown, true);
    return () => {
      document.removeEventListener("keydown", onKey, true);
      document.removeEventListener("pointerdown", onPointerDown, true);
    };
  }, [onClose]);

  const left =
    typeof window !== "undefined"
      ? Math.min(x, window.innerWidth - NODE_PANEL_WIDTH - 8)
      : x;
  const top =
    typeof window !== "undefined"
      ? Math.min(y, window.innerHeight - approxHeight - 8)
      : y;

  return (
    <div
      ref={ref}
      className="fixed z-[70] overflow-hidden rounded-[17px] border border-(--panel-border) bg-(--panel-shell) p-px shadow-(--panel-shadow) backdrop-blur-2xl"
      style={{ left: Math.max(8, left), top: Math.max(8, top), width: NODE_PANEL_WIDTH }}
      onPointerDown={(e) => e.stopPropagation()}
    >
      <div className="flex min-h-[37px] items-center justify-between gap-2 px-[13px] py-[5px]">
        <span className="text-[13px] font-medium leading-none text-foreground">{title}</span>
        {headerRight}
      </div>
      <div className="overflow-hidden rounded-t-[13px] border-t border-(--panel-divider) bg-(--panel-bg)">
        {children}
      </div>
    </div>
  );
}

// Scoped restyle of the cmdk input wrapper: the sampled search field is a
// soft rounded fill inside the content card, not a bordered header row. The
// 16px / stroke-2 search glyph is the extracted Figma value (approved
// exception to the icon-system 16+2 prohibition).
export const nodePanelCommandClass =
  "bg-transparent [&_[cmdk-input-wrapper]]:m-2 [&_[cmdk-input-wrapper]]:gap-2 [&_[cmdk-input-wrapper]]:rounded-[11px] [&_[cmdk-input-wrapper]]:border-b-0 [&_[cmdk-input-wrapper]]:bg-(--panel-field) [&_[cmdk-input-wrapper]]:px-[11px] [&_[cmdk-input-wrapper]_svg]:mr-0 [&_[cmdk-input-wrapper]_svg]:size-4 [&_[cmdk-input-wrapper]_svg]:text-(--peek-muted) [&_[cmdk-input-wrapper]_svg]:opacity-100 [&_[cmdk-input-wrapper]_svg]:[stroke-width:2] [&_[cmdk-input]::placeholder]:text-(--panel-placeholder) [&_[cmdk-group]+[cmdk-group]]:mt-[13px]";

// Scoped restyle of cmdk group chrome: 12px regular muted headings sitting
// flush with the list's 11px gutter. Spelled with the same `**:` variants as
// the CommandGroup base so tailwind-merge dedupes deterministically.
export const nodePanelGroupClass =
  "p-0 **:[[cmdk-group-heading]]:px-0 **:[[cmdk-group-heading]]:font-normal **:[[cmdk-group-heading]]:text-[color:var(--peek-muted)]";
