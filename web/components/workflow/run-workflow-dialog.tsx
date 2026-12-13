"use client";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { Play } from "lucide-react";
import { cn } from "@/lib/utils";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";

interface WorkflowInputField {
  key: string;
  type: string;
  description: string;
}

interface RunWorkflowDialogProps {
  showRunDialog: boolean;
  setShowRunDialog: (open: boolean) => void;
  isMobile: boolean;
  workflowInputFields: WorkflowInputField[];
  runInput: Record<string, string>;
  handleRunInputChange: (key: string, value: string) => void;
  runInputErrors: Record<string, string>;
  handleRunWorkflow: () => void;
  triggers: Array<{ id: string; label: string; type: string }>;
  selectedTriggerId: string;
  onTriggerChange: (nodeId: string) => void;
}

export function RunWorkflowDialog({
  showRunDialog,
  setShowRunDialog,
  isMobile,
  workflowInputFields,
  runInput,
  handleRunInputChange,
  runInputErrors,
  handleRunWorkflow,
  triggers,
  selectedTriggerId,
  onTriggerChange,
}: RunWorkflowDialogProps) {
  return (
    <Dialog open={showRunDialog} onOpenChange={setShowRunDialog}>
      <DialogContent className={cn(
        isMobile ? "max-w-[95vw]" : "max-w-md"
      )}>
        <DialogHeader>
          <DialogTitle className={cn(
            "flex items-center",
            isMobile ? "gap-1.5 text-sm" : "gap-2"
          )}>
            <Play strokeWidth={1.5} className={cn(isMobile ? "h-3.5 w-3.5" : "h-4 w-4", "text-(--accent-blue)")} />
            Run workflow
          </DialogTitle>
          <DialogDescription>
            {workflowInputFields.length > 0
              ? "Enter the required input values to run this workflow."
              : "This workflow has no required inputs."}
          </DialogDescription>
        </DialogHeader>
        <div className={cn(isMobile ? "space-y-3 py-1.5" : "space-y-4 py-2")}>
          {triggers.length > 1 && (
            <div className="space-y-2">
              <Label htmlFor="run-trigger" className="text-sm font-medium">Trigger</Label>
              <Select value={selectedTriggerId || undefined} onValueChange={onTriggerChange}>
                <SelectTrigger id="run-trigger" className="h-9 text-xs"><SelectValue placeholder="Choose which trigger fires" /></SelectTrigger>
                <SelectContent>
                  {triggers.map((trigger) => (
                    <SelectItem key={trigger.id} value={trigger.id}>{trigger.label} · {trigger.type.replace(/_trigger$/, "")}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <p className="text-xs text-muted-foreground">This workflow has several entry points. Choose which one this manual run should fire.</p>
            </div>
          )}
          {workflowInputFields.length > 0 ? (
            workflowInputFields.map((field) => (
              <div key={field.key} className={cn(isMobile ? "space-y-1.5" : "space-y-2")}>
                <Label htmlFor={field.key} className={cn(isMobile ? "text-xs" : "text-sm", "font-medium")}>
                  {field.key}
                  <span className="text-destructive" aria-hidden="true">*</span>
                  {field.type && (
                    <span className={cn("ml-2 text-muted-foreground font-normal", isMobile ? "text-xs" : "text-xs")}>
                      ({field.type})
                    </span>
                  )}
                </Label>
                {field.type === 'string' || !field.type ? (
                  <Input
                    id={field.key}
                    value={runInput[field.key] || ''}
                    onChange={(e) => handleRunInputChange(field.key, e.target.value)}
                    placeholder={field.description || `Enter ${field.key}`}
                    required
                    aria-invalid={runInputErrors[field.key] ? true : undefined}
                    aria-describedby={runInputErrors[field.key] ? `${field.key}-error` : undefined}
                    className={cn("font-mono", isMobile ? "text-xs h-8" : "text-xs")}
                  />
                ) : (
                  <Textarea
                    id={field.key}
                    value={runInput[field.key] || ''}
                    onChange={(e) => handleRunInputChange(field.key, e.target.value)}
                    placeholder={field.description || `Enter ${field.key} (JSON format for ${field.type})`}
                    rows={isMobile ? 2 : 3}
                    required
                    aria-invalid={runInputErrors[field.key] ? true : undefined}
                    aria-describedby={runInputErrors[field.key] ? `${field.key}-error` : undefined}
                    className={cn("font-mono", isMobile ? "text-xs" : "text-xs")}
                  />
                )}
                {runInputErrors[field.key] && (
                  <p id={`${field.key}-error`} className="text-xs text-destructive">
                    {runInputErrors[field.key]}
                  </p>
                )}
                {field.description && (
                  <p className={cn("text-muted-foreground", isMobile ? "text-xs" : "text-xs")}>{field.description}</p>
                )}
              </div>
            ))
          ) : (
            <p className={cn("text-muted-foreground", isMobile ? "text-xs" : "text-sm")}>
              Click Run to start the workflow execution.
            </p>
          )}
        </div>
        <DialogFooter className={cn(isMobile && "gap-2")}>
          <Button
            variant="outline"
            size={isMobile ? "sm" : "default"}
            onClick={() => setShowRunDialog(false)}
          >
            Cancel
          </Button>
          <Button
            onClick={handleRunWorkflow}
            size={isMobile ? "sm" : "default"}
            className="bg-(--accent-blue) text-white hover:bg-(--accent-blue)/90 focus-visible:bg-(--accent-blue)/90"
          >
            <Play strokeWidth={1.5} className={cn(isMobile ? "h-3 w-3 mr-1" : "h-3.5 w-3.5 mr-1.5")} />
            Run workflow
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
