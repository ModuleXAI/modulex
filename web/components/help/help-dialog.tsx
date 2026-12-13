// Modified for the self-hosted version of ModuleX.
"use client"

import Link from "next/link"
import { BookOpen, KeyRound, ShieldCheck } from "lucide-react"
import {
  Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle,
} from "@/components/ui/dialog"

export function HelpDialog({ open, onOpenChange }: {
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Workspace help</DialogTitle>
          <DialogDescription>Open a guide hosted by this installation.</DialogDescription>
        </DialogHeader>
        <div className="divide-y divide-border rounded-lg border">
          {([
            ["start", BookOpen, "Build a workflow"],
            ["credentials", KeyRound, "Connect a model or tool"],
            ["privacy", ShieldCheck, "Data, privacy and support"],
          ] as const).map(([id, Icon, title]) => (
            <Link href={`/guide#${id}`} key={id} target="_blank" rel="noreferrer"
              className="flex items-center gap-3 px-4 py-3 text-sm hover:bg-muted">
              <Icon size={16} aria-hidden />{title}
            </Link>
          ))}
        </div>
      </DialogContent>
    </Dialog>
  )
}
