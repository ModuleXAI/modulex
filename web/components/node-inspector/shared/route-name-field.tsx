"use client";

import { useState } from "react";
import { Input } from "@/components/ui/input";
import { routeKeyError } from "@/lib/workflow/routing-node";

export interface RouteNameFieldProps {
  /** The committed route key. */
  value: string;
  /** Every other route key on this node — a rename onto one destroys it. */
  otherNames: string[];
  /** Called only with a name that is safe to write. */
  onCommit: (next: string) => void;
  disabled?: boolean;
  "aria-label"?: string;
}

/**
 * The route-name input, split into a local draft and a gated commit.
 *
 * Both halves are required and they pull in opposite directions. The design
 * system says user input is preserved on error rather than swallowed, so what
 * the user typed has to stay on screen and be flagged. The backend says an
 * invalid key must never enter the document: live edits ride the collaborative
 * layer, so an invalid key would sit in the room's in-memory schema and
 * broadcast to peers while every batch containing it is refused by the
 * database — the user watches their work on screen and loses it, with no error
 * anywhere. Holding the text locally and committing only valid names satisfies
 * both: the field shows the typed value, the document never sees it.
 *
 * A stored key that is already invalid seeds the draft as-is and shows its
 * error immediately, so it reads as broken and can be edited back to a legal
 * value instead of being silently accepted.
 */
export function RouteNameField({
  value,
  otherNames,
  onCommit,
  disabled,
  "aria-label": ariaLabel = "Route name",
}: RouteNameFieldProps) {
  const [draft, setDraft] = useState(value);

  // Adopt the committed value when it changes from outside this field — a
  // collaborator's rename, or an undo. Our own commits leave value === draft,
  // so they pass through unchanged. Previous-prop-in-state rather than a ref:
  // the React Compiler will not optimize a component that reads a ref during
  // render, and this is the documented shape for the same job.
  const [lastValue, setLastValue] = useState(value);
  if (lastValue !== value) {
    setLastValue(value);
    setDraft(value);
  }

  const error = routeKeyError(draft, otherNames);
  const errorId = error ? `route-name-error-${value || "blank"}` : undefined;

  return (
    <div className="min-w-0 flex-1 space-y-1">
      <Input
        value={draft}
        onChange={(event) => {
          const next = event.target.value;
          setDraft(next);
          if (!routeKeyError(next, otherNames)) onCommit(next);
        }}
        placeholder="e.g. sales"
        aria-label={ariaLabel}
        aria-invalid={error ? true : undefined}
        aria-describedby={errorId}
        disabled={disabled}
        autoComplete="off"
        spellCheck={false}
        className="h-7 text-xs font-mono"
      />
      {error && (
        <p id={errorId} role="alert" className="px-1 text-xs text-destructive">
          {error}
        </p>
      )}
    </div>
  );
}
