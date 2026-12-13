"use client";

import { memo } from "react";
import { SectionWrapper } from "../sections/section-wrapper";
import { Square, CheckCircle2 } from "lucide-react";
import type { NodeInspectorCommonProps } from "../inspector-shell";

export interface EndInspectorProps extends NodeInspectorCommonProps {}

function EndInspectorComponent({ node }: EndInspectorProps) {
  return (
    <div className="space-y-4">
      <SectionWrapper title="Workflow End" icon={<Square size={16} strokeWidth={1.5} />} defaultOpen>
        <div className="flex flex-col items-center justify-center py-6 text-center">
          <div className="w-12 h-12 rounded-xl bg-(--status-success-0) flex items-center justify-center mb-3">
            <CheckCircle2 size={16} strokeWidth={1.5} className="text-(--status-success-1)" />
          </div>
          <p className="text-sm font-medium">Workflow complete</p>
          <p className="text-xs text-muted-foreground mt-1 max-w-[200px]">
            This node marks the end of your workflow. No configuration needed.
          </p>
        </div>
      </SectionWrapper>

      <div className="text-xs text-muted-foreground p-3 bg-fill-3 rounded-lg border">
        <p className="font-medium mb-1">Note:</p>
        <ul className="list-disc list-inside space-y-0.5 opacity-80">
          <li>Nodes without outgoing edges also terminate the workflow</li>
          <li>This node is optional but provides a clear visual endpoint</li>
          <li>Connect upstream nodes to this for explicit workflow completion</li>
        </ul>
      </div>
    </div>
  );
}

export const EndInspector = memo(EndInspectorComponent);
