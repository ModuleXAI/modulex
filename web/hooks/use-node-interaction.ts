import { useCallback, Dispatch, SetStateAction } from 'react'
import { useReactFlow } from '@xyflow/react'
import type { Node as FlowNode } from '@xyflow/react'
import type { ValidationError } from '@/hooks/use-workflow-validation'
import type { useOptionalWorkflowSocketContext } from '@/contexts/workflow-socket-context'
import { absoluteNodePosition } from '@/lib/workflow/container-nodes'
import { NODE_MIN_HEIGHT, NODE_WIDTH } from '@/lib/workflow/layout-geometry'

type WsContext = ReturnType<typeof useOptionalWorkflowSocketContext>
type ReactFlowInstance = ReturnType<typeof useReactFlow>

interface UseNodeInteractionOptions {
  nodes: FlowNode[]
  reactFlowInstance: ReactFlowInstance
  wsContext: WsContext
  isRunning: boolean
  isChatTargetSelectionMode: boolean
  setSelectedNode: Dispatch<SetStateAction<FlowNode | null>>
  setFollowingUserId: Dispatch<SetStateAction<string | null>>
  setChatSelectedTargets: Dispatch<SetStateAction<string[]>>
  // Screen-px width of the desktop side-peek overlay strip covering the right
  // edge of the canvas (insets included); 0 when nothing overlays the canvas.
  sidePeekClearancePx?: number
}

export function useNodeInteraction({
  nodes,
  reactFlowInstance,
  wsContext,
  isRunning,
  isChatTargetSelectionMode,
  setSelectedNode,
  setFollowingUserId,
  setChatSelectedTargets,
  sidePeekClearancePx = 0,
}: UseNodeInteractionOptions) {
  // Centers (x, y) in the VISIBLE canvas: with an overlay covering the right
  // edge, the visible midpoint sits sidePeekClearancePx / 2 screen px left of
  // the container midpoint setCenter targets, so shift the point right by
  // that amount converted to flow units.
  const centerInVisibleCanvas = useCallback(
    (x: number, y: number, zoom: number, duration: number) => {
      reactFlowInstance.setCenter(x + sidePeekClearancePx / 2 / zoom, y, { zoom, duration })
    },
    [reactFlowInstance, sidePeekClearancePx]
  );
  const handleNodeDoubleClick = useCallback((_event: React.MouseEvent, node: FlowNode) => {
    // Zoom in on double click (same behavior as pane double click)
    reactFlowInstance.zoomIn({ duration: 300 });
  }, [reactFlowInstance]);

  const handleNodeClick = useCallback((_event: React.MouseEvent, node: FlowNode) => {
    // Cancel follow on node click
    setFollowingUserId(null);

    // Disable node selection while workflow is running
    if (isRunning) return;

    // Handle chat target selection mode
    if (isChatTargetSelectionMode) {
      // Don't allow selecting start/end nodes as targets
      if (node.id === '__start__') return;

      const nodeLabel = String(node.data?.label || node.id);
      setChatSelectedTargets(prev => {
        if (prev.includes(nodeLabel)) {
          // Remove if already selected
          return prev.filter(t => t !== nodeLabel);
        } else {
          // Add to selection
          return [...prev, nodeLabel];
        }
      });
      return; // Don't open inspector when in target selection mode
    }

    setSelectedNode(node);
  }, [isRunning, isChatTargetSelectionMode, setChatSelectedTargets, setFollowingUserId, setSelectedNode]);

  const handlePaneClick = useCallback(() => {
    setSelectedNode(null);
    setFollowingUserId(null); // Cancel follow on canvas click
    // Don't exit target selection mode on pane click - user might want to continue selecting
  }, [setFollowingUserId, setSelectedNode]);

  // Handle validation error click - focuses node and opens peek config
  const handleValidationErrorClick = useCallback((error: ValidationError) => {
    // Find the node by ID
    const targetNode = nodes.find(n => n.id === error.nodeId);
    if (!targetNode) return;

    // Center the view on the node
    if (reactFlowInstance && targetNode.position) {
      const position = absoluteNodePosition(targetNode, nodes)
      centerInVisibleCanvas(
        position.x + (targetNode.measured?.width || Number(targetNode.style?.width) || NODE_WIDTH) / 2,
        position.y + (targetNode.measured?.height || Number(targetNode.style?.height) || NODE_MIN_HEIGHT) / 2,
        1,
        300
      );
    }

    // Always open the node inspector (peek) when clicking on an error
    setSelectedNode(targetNode);
  }, [nodes, reactFlowInstance, centerInVisibleCanvas, setSelectedNode]);

  // Handle user avatar click - navigate to the user's cursor position
  const handleUserAvatarClick = useCallback((user: { userId: string; cursor: { nodeId: string } | null }) => {
    // First try to go to the node they're viewing
    if (user.cursor?.nodeId) {
      const targetNode = nodes.find(n => n.id === user.cursor?.nodeId);
      if (targetNode && reactFlowInstance && targetNode.position) {
        const position = absoluteNodePosition(targetNode, nodes)
        centerInVisibleCanvas(
          position.x + (targetNode.measured?.width || Number(targetNode.style?.width) || NODE_WIDTH) / 2,
          position.y + (targetNode.measured?.height || Number(targetNode.style?.height) || NODE_MIN_HEIGHT) / 2,
          1,
          300
        );
        return;
      }
    }

    // Fallback: use their remote cursor position from the canvas
    const remoteCursor = wsContext?.remoteCursors.get(user.userId);
    if (remoteCursor && reactFlowInstance) {
      centerInVisibleCanvas(remoteCursor.x, remoteCursor.y, 1, 300);
    }
  }, [nodes, reactFlowInstance, wsContext?.remoteCursors, centerInVisibleCanvas]);

  return {
    handleNodeDoubleClick,
    handleNodeClick,
    handlePaneClick,
    handleValidationErrorClick,
    handleUserAvatarClick,
  };
}
