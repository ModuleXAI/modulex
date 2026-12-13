import { useCallback } from 'react'
import { useReactFlow } from '@xyflow/react'
import type { useOptionalWorkflowSocketContext } from '@/contexts/workflow-socket-context'

type WsContext = ReturnType<typeof useOptionalWorkflowSocketContext>
type ReactFlowInstance = ReturnType<typeof useReactFlow>

interface UseCursorTrackingOptions {
  wsContext: WsContext
  reactFlowInstance: ReactFlowInstance
}

export function useCursorTracking({ wsContext, reactFlowInstance }: UseCursorTrackingOptions) {
  // Handle mouse move on pane for cursor tracking
  // Skip when idle to save CPU (no need to track cursor when disconnected)
  const handlePaneMouseMove = useCallback((event: React.MouseEvent) => {
    if (!wsContext?.emitCursorMove || wsContext.isIdle) return;

    // Get the viewport position from ReactFlow
    const bounds = (event.target as HTMLElement).closest('.react-flow')?.getBoundingClientRect();
    if (!bounds) return;

    // Convert screen position to flow coordinates
    const flowPosition = reactFlowInstance?.screenToFlowPosition({
      x: event.clientX,
      y: event.clientY,
    });

    if (flowPosition) {
      wsContext.emitCursorMove({
        x: flowPosition.x,
        y: flowPosition.y,
      });
    }
  }, [wsContext, reactFlowInstance]);

  return { handlePaneMouseMove };
}
