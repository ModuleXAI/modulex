"use client";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Loader2, Pencil } from "lucide-react";
import { cn } from "@/lib/utils";

interface RenameWorkflowDialogProps {
  showRenameDialog: boolean;
  setShowRenameDialog: (open: boolean) => void;
  isRenaming: boolean;
  setRenameValue: (value: string) => void;
  currentWorkflowName: string;
  renameValue: string;
  handleRenameWorkflow: (newName: string) => void;
  isMobile: boolean;
}

export function RenameWorkflowDialog({
  showRenameDialog,
  setShowRenameDialog,
  isRenaming,
  setRenameValue,
  currentWorkflowName,
  renameValue,
  handleRenameWorkflow,
  isMobile,
}: RenameWorkflowDialogProps) {
  return (
    <Dialog
      open={showRenameDialog}
      onOpenChange={(open) => {
        if (!isRenaming) {
          setShowRenameDialog(open);
          if (open) {
            setRenameValue(currentWorkflowName);
          }
        }
      }}
    >
      <DialogContent className={cn("sm:max-w-md", isMobile && "max-w-[95vw]")}>
        <DialogHeader>
          <DialogTitle className={cn("flex items-center gap-2", isMobile && "text-sm")}>
            <Pencil size={16} strokeWidth={1.5} className="text-muted-foreground" aria-hidden />
            Rename workflow
          </DialogTitle>
          <DialogDescription className={cn(isMobile && "text-xs")}>
            Choose a clear, descriptive name. You can change this anytime.
          </DialogDescription>
        </DialogHeader>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (renameValue.trim() && !isRenaming) {
              handleRenameWorkflow(renameValue);
            }
          }}
          className="space-y-4 pt-2"
        >
          <div className="space-y-1.5">
            <Label
              htmlFor="workflow-rename-input"
              className="text-xs font-medium text-muted-foreground"
            >
              Workflow name
            </Label>
            <Input
              id="workflow-rename-input"
              value={renameValue}
              onChange={(e) => setRenameValue(e.target.value)}
              disabled={isRenaming}
              placeholder="My new workflow"
              autoFocus
              autoComplete="off"
              spellCheck={false}
              className={cn(isMobile && "text-sm")}
            />
          </div>
          <DialogFooter className={cn(isMobile && "gap-2")}>
            <Button
              type="button"
              variant="outline"
              size={isMobile ? "sm" : "default"}
              onClick={() => setShowRenameDialog(false)}
              disabled={isRenaming}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              size={isMobile ? "sm" : "default"}
              disabled={!renameValue.trim() || isRenaming}
              className="gap-2"
            >
              {isRenaming ? (
                <>
                  <Loader2 size={14} strokeWidth={2} className="animate-spin" aria-hidden />
                  Renaming…
                </>
              ) : (
                "Rename"
              )}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
