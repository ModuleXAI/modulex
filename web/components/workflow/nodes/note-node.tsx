"use client";

import { memo } from "react";
import { Copy, Pencil, StickyNote, Trash2 } from "lucide-react";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useNodeContext } from "@/contexts/node-contexts";
import { cn } from "@/lib/utils";
import { NODE_WIDTH } from "@/lib/workflow/layout-geometry";

export const NoteNode = memo(({
  id,
  data,
  selected,
}: {
  id: string;
  data: Record<string, unknown>;
  selected?: boolean;
}) => {
  const {
    isViewOnly,
    onDelete,
    onDuplicate,
    onEdit,
  } = useNodeContext();
  const config = (data.note_config || {}) as { text?: string; color?: string | null };
  const text = config.text?.trim();

  return (
    <article
      aria-label={`Note: ${text || "Empty note"}`}
      className={cn(
        "relative overflow-hidden rounded-lg border border-(--field-border) bg-(--field-section-bg) shadow-xs",
        "transition-[box-shadow,border-color] duration-150",
        selected && "border-(--border-strong) shadow-focus",
      )}
      style={{ width: NODE_WIDTH, minWidth: NODE_WIDTH, maxWidth: NODE_WIDTH }}
    >
      <div className="h-1 w-full bg-(--status-warning-1)" style={config.color ? { backgroundColor: config.color } : undefined} />
      <div className="flex items-center gap-2 px-3 pt-2.5">
        <StickyNote size={14} strokeWidth={1.5} className="shrink-0 text-muted-foreground" aria-hidden="true" />
        <span className="text-xs font-medium text-muted-foreground">Note</span>
        {!isViewOnly && (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <button
                type="button"
                aria-label="Note actions"
                className="nodrag nopan ml-auto flex h-6 w-6 items-center justify-center rounded-md text-muted-foreground hover:bg-fill-2 hover:text-foreground focus-visible:bg-fill-2 focus-visible:text-foreground"
              >
                <span aria-hidden="true">•••</span>
              </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-40">
              {onEdit && <DropdownMenuItem onSelect={() => onEdit(id)}><Pencil size={14} strokeWidth={1.5} />Edit</DropdownMenuItem>}
              <DropdownMenuItem onSelect={() => onDuplicate(id)}><Copy size={14} strokeWidth={1.5} />Duplicate</DropdownMenuItem>
              <DropdownMenuSeparator />
              <DropdownMenuItem variant="destructive" onSelect={() => onDelete(id)}><Trash2 size={14} strokeWidth={1.5} />Delete</DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        )}
      </div>
      <p className={cn("whitespace-pre-wrap break-words px-3 pb-3 pt-2 text-sm leading-relaxed text-foreground", !text && "italic text-muted-foreground")}>
        {text || "Add a note in the Config panel."}
      </p>
    </article>
  );
});

NoteNode.displayName = "NoteNode";
