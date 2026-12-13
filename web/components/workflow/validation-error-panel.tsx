"use client";

import { AlertCircle, AlertTriangle, Lightbulb, X } from "lucide-react";
import { cn } from "@/lib/utils";
import { statusBadgeClass } from "@/lib/status-styles";
import type { ValidationError } from "@/hooks/use-workflow-validation";

interface ValidationErrorPanelProps {
  validationErrors: ValidationError[];
  isMobile: boolean;
  isTablet: boolean;
  setValidationErrors: (errors: ValidationError[]) => void;
  handleValidationErrorClick: (error: ValidationError) => void;
}

export function ValidationErrorPanel({
  validationErrors,
  isMobile,
  isTablet,
  setValidationErrors,
  handleValidationErrorClick,
}: ValidationErrorPanelProps) {
  const hasErrors = validationErrors.some((error) => (error.severity || "error") === "error");
  const hasWarnings = validationErrors.some((error) => error.severity === "warning");
  const summaryTone = hasErrors
    ? "text-destructive"
    : hasWarnings
      ? "text-(--status-pending-1)"
      : "text-(--status-info-1)";
  const SummaryIcon = hasErrors ? AlertCircle : hasWarnings ? AlertTriangle : Lightbulb;

  return (
    // Desktop right offset clears the floating side-peek panel (8+348+8+8).
    <div className={cn("absolute z-50 pointer-events-auto", (isMobile || isTablet) ? "top-2 right-2" : "top-4 right-[372px]")}>
      <div className={cn(
        "rounded-lg border bg-(--bg-overlay) shadow-md",
        hasErrors
          ? "border-destructive/30"
          : hasWarnings
            ? "border-(--status-pending-br)"
            : "border-(--status-info-br)",
        isMobile ? "p-1.5 max-w-[200px]" : "p-2 max-w-[280px]"
      )}>
        <div className={cn("flex items-center justify-between", isMobile ? "mb-1" : "mb-1.5")}>
          <div className={cn("flex items-center", summaryTone, isMobile ? "gap-1" : "gap-1.5")}>
            <SummaryIcon strokeWidth={1.5} className={cn(isMobile ? "h-2.5 w-2.5" : "h-3 w-3")} />
            <span className="font-medium text-[11px]">
              {validationErrors.length}{' '}
              {hasErrors
                ? validationErrors.length === 1 ? 'issue' : 'issues'
                : hasWarnings
                  ? validationErrors.length === 1 ? 'warning' : 'warnings'
                  : 'advice'}
            </span>
          </div>
          <button
            onClick={() => setValidationErrors([])}
            aria-label="Dismiss validation issues"
            className="text-muted-foreground hover:text-foreground focus-visible:text-foreground transition-colors"
          >
            <X size={12} strokeWidth={1.5} />
          </button>
        </div>
        <div className={cn("space-y-1 overflow-y-auto", isMobile ? "max-h-[80px]" : "max-h-[120px]")}>
          {validationErrors.map((error, index) => {
            const severity = error.severity || "error";
            return (
              <button
              key={`${error.nodeId}-${index}`}
              onClick={() => handleValidationErrorClick(error)}
              className={cn(
                "w-full text-left rounded border border-transparent transition-colors group",
                severity === "error"
                  ? "bg-destructive/5 hover:bg-destructive/10 focus-visible:bg-destructive/10 hover:border-destructive/20 focus-visible:border-destructive/20"
                  : severity === "warning"
                    ? "bg-(--status-pending-0) hover:border-(--status-pending-br) focus-visible:border-(--status-pending-br)"
                    : "bg-(--status-info-0) hover:border-(--status-info-br) focus-visible:border-(--status-info-br)",
                isMobile ? "px-1.5 py-0.5 text-[11px]" : "px-2 py-1 text-[11px]"
              )}
            >
              <div className={cn("flex items-center", isMobile ? "gap-1" : "gap-1.5")}>
                <span className="font-medium text-foreground truncate">
                  {error.nodeName}
                </span>
                {error.code && (
                  <span className="truncate font-mono text-[10px] text-muted-foreground">
                    {error.code}
                  </span>
                )}
                {error.type === 'credential' && (
                  <span className={cn("rounded", statusBadgeClass.warning, isMobile ? "text-[11px] px-0.5" : "text-[11px] px-1 py-0.5")}>
                    cred
                  </span>
                )}
                {error.type === 'orphaned' && (
                  <span className={cn("rounded", statusBadgeClass.pending, isMobile ? "text-[11px] px-0.5" : "text-[11px] px-1 py-0.5")}>
                    disc
                  </span>
                )}
                {error.type === 'connection' && (
                  <span className={cn("rounded", statusBadgeClass.info, isMobile ? "text-[11px] px-0.5" : "text-[11px] px-1 py-0.5")}>
                    conn
                  </span>
                )}
              </div>
              {!isMobile && <p className="text-muted-foreground truncate mt-0.5">{error.message}</p>}
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}
