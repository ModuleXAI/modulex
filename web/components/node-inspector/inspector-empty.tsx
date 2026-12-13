"use client";

import { memo } from "react";
import { MousePointerClick } from "lucide-react";

function InspectorEmptyComponent() {
  return (
    <div className="flex flex-col items-center justify-center h-full text-muted-foreground p-4">
      <div className="w-10 h-10 rounded-lg bg-fill-2 flex items-center justify-center mb-3">
        <MousePointerClick size={16} strokeWidth={1.5} className="opacity-40" />
      </div>
      <p className="text-xs font-medium">No node selected</p>
      <p className="text-xs mt-1 text-center max-w-[160px] text-muted-foreground">
        Click on a node to configure
      </p>
    </div>
  );
}

export const InspectorEmpty = memo(InspectorEmptyComponent);
