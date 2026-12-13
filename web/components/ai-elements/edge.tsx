import {
  BaseEdge,
  type EdgeProps,
  getBezierPath,
  getSmoothStepPath,
  EdgeLabelRenderer,
  type InternalNode,
  type Node,
  Position,
  useInternalNode,
  useReactFlow,
} from "@xyflow/react";
import { RefreshCw, Trash2, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { cn } from "@/lib/utils";
import {
  sourcePortSide,
  targetPortSide,
  type PortSide,
} from "@/lib/workflow/port-orientation";

// Loop edges ride the logic-family aliases (--edge-loop-*, QA ruling
// 2026-07-15) and match the loop handles; subtle by design — loops stay
// distinguishable from normal edges via dash pattern and the loop chip.
// They also keep orthogonal smoothstep routing while flow edges (Default/
// Animated/Temporary) are bezier: their Top→Top handle geometry degenerates
// under bezier, and the angular shape separates cycles from forward flow.
const LOOP_EDGE_COLOR = "var(--edge-loop-stroke)";

// Hover with a grace period: the pointer briefly leaves the SVG path (or the
// label chip) while travelling to the floating action buttons — an immediate
// hover-off unmounts the target mid-flight and makes the delete icon nearly
// unclickable (QA 2026-07-19). The timer keeps the affordance alive across
// that gap.
const HOVER_GRACE_MS = 250;

function useEdgeHover() {
  const [isHovered, setIsHoveredState] = useState(false);
  const timerRef = useRef<number | null>(null);
  const clear = () => {
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  };
  const setIsHovered = useCallback((next: boolean) => {
    clear();
    if (next) {
      setIsHoveredState(true);
    } else {
      timerRef.current = window.setTimeout(() => setIsHoveredState(false), HOVER_GRACE_MS);
    }
  }, []);
  useEffect(() => clear, []);
  return { isHovered, setIsHovered };
}

const Temporary = ({
  id,
  sourceX,
  sourceY,
  targetX,
  targetY,
  sourcePosition,
  targetPosition,
}: EdgeProps) => {
  const [edgePath] = getBezierPath({
    sourceX,
    sourceY,
    sourcePosition,
    targetX,
    targetY,
    targetPosition,
  });

  return (
    <BaseEdge
      className="stroke-1 stroke-ring"
      id={id}
      path={edgePath}
      style={{
        strokeDasharray: "5, 5",
      }}
    />
  );
};

const getHandleCoordsByPosition = (
  node: InternalNode<Node>,
  handlePosition: Position,
  handleType: "source" | "target",
  handleId?: string | null
) => {
  // If handleId is provided, find by ID first; otherwise fall back to position
  const handle = handleId
    ? node.internals.handleBounds?.[handleType]?.find((h) => h.id === handleId)
    : node.internals.handleBounds?.[handleType]?.find(
        (h) => h.position === handlePosition
      );

  if (!handle) {
    return [0, 0] as const;
  }

  let offsetX = handle.width / 2;
  let offsetY = handle.height / 2;

  switch (handlePosition) {
    case Position.Left:
      offsetX = 0;
      break;
    case Position.Right:
      offsetX = handle.width;
      break;
    case Position.Top:
      offsetY = 0;
      break;
    case Position.Bottom:
      offsetY = handle.height;
      break;
    default:
      throw new Error(`Invalid handle position: ${handlePosition}`);
  }

  const x = node.internals.positionAbsolute.x + handle.x + offsetX;
  const y = node.internals.positionAbsolute.y + handle.y + offsetY;

  return [x, y] as const;
};

// The side a port sits on has to agree with the Position the node passes to
// <Handle>, because it decides two things at once: the point the path anchors
// to, and the direction its bezier tangent leaves in. The rule itself lives in
// port-orientation.ts so it can be tested without mounting a canvas.
const PORT_SIDE_POSITION: Record<PortSide, Position> = {
  top: Position.Top,
  right: Position.Right,
  bottom: Position.Bottom,
  left: Position.Left,
};

const getEdgeParams = (
  source: InternalNode<Node>,
  target: InternalNode<Node>,
  sourceHandleId?: string | null,
  targetHandleId?: string | null
) => {
  const sourcePos =
    PORT_SIDE_POSITION[sourcePortSide(source.data?.port_orientation, sourceHandleId)];
  const targetPos =
    PORT_SIDE_POSITION[targetPortSide(target.data?.port_orientation, targetHandleId)];

  const [sx, sy] = getHandleCoordsByPosition(source, sourcePos, "source", sourceHandleId);
  const [tx, ty] = getHandleCoordsByPosition(target, targetPos, "target", targetHandleId);

  return {
    sx,
    sy,
    tx,
    ty,
    sourcePos,
    targetPos,
  };
};

// Reusable action buttons component for edges
const EdgeActionButtons = ({
  labelX,
  labelY,
  onDelete,
  onConvertToLoop,
  isHovered,
  setIsHovered,
  showLoopOption = true,
}: {
  labelX: number;
  labelY: number;
  onDelete: () => void;
  onConvertToLoop?: () => void;
  isHovered: boolean;
  setIsHovered: (value: boolean) => void;
  showLoopOption?: boolean;
}) => {
  return (
    <EdgeLabelRenderer>
      <div
        className="nodrag nopan"
        style={{
          position: "absolute",
          transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)`,
          pointerEvents: "all",
        }}
        onMouseEnter={() => setIsHovered(true)}
        onMouseLeave={() => setIsHovered(false)}
      >
        <div
          className={cn(
            "flex flex-col items-center gap-1.5 transition-opacity duration-150",
            isHovered ? "opacity-100" : "opacity-0 pointer-events-none"
          )}
        >
          {/* Convert to Loop button — quiet circle in the loop accent */}
          {showLoopOption && onConvertToLoop && (
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                onConvertToLoop();
              }}
              aria-label="Convert edge to loop"
              className="flex h-7 w-7 cursor-pointer items-center justify-center rounded-full
                border border-(--node-row-border) bg-(--node-bg) text-(--edge-loop-stroke)
                shadow-sm transition-transform duration-150
                hover:scale-105 hover:text-foreground focus-visible:scale-105 focus-visible:text-foreground"
              title="Convert to Loop"
            >
              <RefreshCw size={13} strokeWidth={1.5} aria-hidden="true" />
            </button>
          )}
          {/* Delete button — red filled circle with white trash (sampled) */}
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              onDelete();
            }}
            aria-label="Delete edge"
            className="flex h-7 w-7 cursor-pointer items-center justify-center rounded-full
              bg-destructive text-white shadow-md
              transition-transform duration-150
              hover:scale-105 hover:bg-destructive/90 focus-visible:scale-105 focus-visible:bg-destructive/90"
            title="Delete edge"
          >
            <Trash2 size={13} strokeWidth={1.5} aria-hidden="true" />
          </button>
        </div>
      </div>
    </EdgeLabelRenderer>
  );
};

// Legacy delete button for backward compatibility
const EdgeDeleteButton = ({
  labelX,
  labelY,
  onDelete,
  isHovered,
  setIsHovered,
}: {
  labelX: number;
  labelY: number;
  onDelete: () => void;
  isHovered: boolean;
  setIsHovered: (value: boolean) => void;
}) => {
  return (
    <EdgeActionButtons
      labelX={labelX}
      labelY={labelY}
      onDelete={onDelete}
      isHovered={isHovered}
      setIsHovered={setIsHovered}
      showLoopOption={false}
    />
  );
};

const Default = ({ id, source, target, sourceHandleId, targetHandleId, markerEnd, style, data }: EdgeProps) => {
  const sourceNode = useInternalNode(source);
  const targetNode = useInternalNode(target);
  const { deleteElements } = useReactFlow();
  const { isHovered, setIsHovered } = useEdgeHover();

  if (!(sourceNode && targetNode)) {
    return null;
  }

  const { sx, sy, tx, ty, sourcePos, targetPos } = getEdgeParams(
    sourceNode,
    targetNode,
    sourceHandleId,
    targetHandleId
  );

  const [edgePath, labelX, labelY] = getBezierPath({
    sourceX: sx,
    sourceY: sy,
    sourcePosition: sourcePos,
    targetX: tx,
    targetY: ty,
    targetPosition: targetPos,
  });

  const onDeleteEdge = () => {
    // Route through deleteElements so the removal reaches the canvas'
    // onEdgesChange pipeline — a bare setEdges(filter) skipped the loop-
    // config cleanup (body_target/body_end/exit_target), so loop edges
    // resurrected from config on the next schema sync (QA 2026-07-19).
    void deleteElements({ edges: [{ id }] });
  };

  const onConvertToLoop = () => {
    // Dispatch custom event to open loop configuration modal
    const event = new CustomEvent("loop:create", {
      detail: { edgeId: id, source, target, data },
    });
    window.dispatchEvent(event);
  };

  // Check if this is a conditional or back edge - don't show loop option for these
  const isConditional = data?.isConditional;
  const isBackEdge = data?.isBackEdge;
  const showLoopOption = !isConditional && !isBackEdge;

  return (
    <g
      className="react-flow__edge-interaction"
      onMouseEnter={() => setIsHovered(true)}
      onMouseLeave={() => setIsHovered(false)}
    >
      {/* Invisible wider path for easier hover detection */}
      <path
        d={edgePath}
        fill="none"
        strokeWidth={20}
        stroke="transparent"
        style={{ cursor: "pointer" }}
      />
      <BaseEdge id={id} markerEnd={markerEnd} path={edgePath} style={style} />
      <EdgeActionButtons
        labelX={labelX}
        labelY={labelY}
        onDelete={onDeleteEdge}
        onConvertToLoop={showLoopOption ? onConvertToLoop : undefined}
        isHovered={isHovered}
        setIsHovered={setIsHovered}
        showLoopOption={showLoopOption}
      />
    </g>
  );
};

const Animated = ({ id, source, target, sourceHandleId, targetHandleId, markerEnd, style }: EdgeProps) => {
  const sourceNode = useInternalNode(source);
  const targetNode = useInternalNode(target);
  const { deleteElements } = useReactFlow();
  const { isHovered, setIsHovered } = useEdgeHover();

  if (!(sourceNode && targetNode)) {
    return null;
  }

  const { sx, sy, tx, ty, sourcePos, targetPos } = getEdgeParams(
    sourceNode,
    targetNode,
    sourceHandleId,
    targetHandleId
  );

  const [edgePath, labelX, labelY] = getBezierPath({
    sourceX: sx,
    sourceY: sy,
    sourcePosition: sourcePos,
    targetX: tx,
    targetY: ty,
    targetPosition: targetPos,
  });

  const onDeleteEdge = () => {
    // Route through deleteElements so the removal reaches the canvas'
    // onEdgesChange pipeline — a bare setEdges(filter) skipped the loop-
    // config cleanup (body_target/body_end/exit_target), so loop edges
    // resurrected from config on the next schema sync (QA 2026-07-19).
    void deleteElements({ edges: [{ id }] });
  };

  return (
    <g
      className="react-flow__edge-interaction"
      onMouseEnter={() => setIsHovered(true)}
      onMouseLeave={() => setIsHovered(false)}
    >
      {/* Invisible wider path for easier hover detection */}
      <path
        d={edgePath}
        fill="none"
        strokeWidth={20}
        stroke="transparent"
        style={{ cursor: "pointer" }}
      />
      <BaseEdge id={id} markerEnd={markerEnd} path={edgePath} style={style} />
      {/* Canvas-domain blue, not --primary: selected edges stroke with
          --accent-blue, so the traveling dot must match it */}
      <circle fill="var(--accent-blue)" r="4">
        <animateMotion dur="2s" path={edgePath} repeatCount="indefinite" />
      </circle>
      <EdgeDeleteButton
        labelX={labelX}
        labelY={labelY}
        onDelete={onDeleteEdge}
        isHovered={isHovered}
        setIsHovered={setIsHovered}
      />
    </g>
  );
};

// Loop edge label component - simplified, minimal design
const LoopEdgeLabel = ({
  labelX,
  labelY,
  isHovered,
  setIsHovered,
  onDelete,
}: {
  labelX: number;
  labelY: number;
  isHovered: boolean;
  setIsHovered: (value: boolean) => void;
  onDelete: () => void;
}) => {
  return (
    <EdgeLabelRenderer>
      <div
        className="nodrag nopan"
        style={{
          position: "absolute",
          transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)`,
          pointerEvents: "all",
        }}
        onMouseEnter={() => setIsHovered(true)}
        onMouseLeave={() => setIsHovered(false)}
      >
        {/* Minimal label - just loop icon */}
        <div
          className={cn(
            "flex items-center justify-center w-5 h-5 rounded-full bg-(--edge-loop-soft) text-(--edge-loop-stroke) shadow-xs cursor-pointer transition-colors duration-150",
            isHovered && "scale-125 shadow-md"
          )}
          title="Loop edge"
        >
          <RefreshCw size={12} strokeWidth={1.5} aria-hidden="true" />
        </div>

        {/* Delete button on hover */}
        {isHovered && (
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              onDelete();
            }}
            aria-label="Delete loop edge"
            className="absolute left-full top-1/2 -translate-y-1/2 ml-1 flex items-center justify-center w-5 h-5 rounded-full
              bg-destructive text-destructive-foreground
              shadow-xs cursor-pointer border-0 transition-transform duration-150
              hover:scale-110 focus-visible:scale-110"
            title="Delete"
          >
            <Trash2 size={12} strokeWidth={1.5} aria-hidden="true" />
          </button>
        )}
      </div>
    </EdgeLabelRenderer>
  );
};

// Loop edge - loop-accent styling (--edge-loop-*) with loop icon chip
const Loop = ({
  id,
  source,
  target,
  sourceHandleId,
  targetHandleId,
  markerEnd,
  style,
  data,
}: EdgeProps) => {
  const sourceNode = useInternalNode(source);
  const targetNode = useInternalNode(target);
  const { deleteElements } = useReactFlow();
  const { isHovered, setIsHovered } = useEdgeHover();

  if (!(sourceNode && targetNode)) {
    return null;
  }

  const { sx, sy, tx, ty, sourcePos, targetPos } = getEdgeParams(
    sourceNode,
    targetNode,
    sourceHandleId,
    targetHandleId
  );

  const [edgePath, labelX, labelY] = getSmoothStepPath({
    sourceX: sx,
    sourceY: sy,
    sourcePosition: sourcePos,
    targetX: tx,
    targetY: ty,
    targetPosition: targetPos,
  });

  const onDeleteEdge = () => {
    // Route through deleteElements so the removal reaches the canvas'
    // onEdgesChange pipeline — a bare setEdges(filter) skipped the loop-
    // config cleanup (body_target/body_end/exit_target), so loop edges
    // resurrected from config on the next schema sync (QA 2026-07-19).
    void deleteElements({ edges: [{ id }] });
  };

  // Extract loop info from edge data
  const loopInfo = data as {
    isCycleEdge?: boolean;
    isBodyEdge?: boolean;
  } | undefined;

  // Determine edge style based on edge type
  const isCycleEdge = loopInfo?.isCycleEdge;
  const edgeStyle = {
    stroke: LOOP_EDGE_COLOR,
    strokeWidth: isCycleEdge ? 2 : 3,
    strokeDasharray: isCycleEdge ? "8,4" : undefined,
    ...style,
  };

  return (
    <g
      className="react-flow__edge-interaction react-flow__edge-loop"
      onMouseEnter={() => setIsHovered(true)}
      onMouseLeave={() => setIsHovered(false)}
    >
      {/* Invisible wider path for easier hover detection */}
      <path
        d={edgePath}
        fill="none"
        strokeWidth={20}
        stroke="transparent"
        style={{ cursor: "pointer" }}
      />
      {/* Main edge path - thicker for loop edges */}
      <BaseEdge id={id} markerEnd={markerEnd} path={edgePath} style={edgeStyle} />
      {/* Flow dot ONLY on the loop-body side (QA 2026-07-19): the exit edge
          is a static hand-off out of the loop, not a flowing one. */}
      {loopInfo?.isBodyEdge && (
        <circle fill={LOOP_EDGE_COLOR} r="4">
          <animateMotion dur="1.5s" path={edgePath} repeatCount="indefinite" />
        </circle>
      )}
      {/* Loop label with icon */}
      <LoopEdgeLabel
        labelX={labelX}
        labelY={labelY}
        isHovered={isHovered}
        setIsHovered={setIsHovered}
        onDelete={onDeleteEdge}
      />
    </g>
  );
};

// Loop cycle edge - dashed edge that goes back from body to loop controller
const LoopCycle = ({
  id,
  source,
  target,
  sourceHandleId,
  targetHandleId,
  markerEnd,
  style,
}: EdgeProps) => {
  const sourceNode = useInternalNode(source);
  const targetNode = useInternalNode(target);
  const { deleteElements } = useReactFlow();
  const { isHovered, setIsHovered } = useEdgeHover();

  if (!(sourceNode && targetNode)) {
    return null;
  }

  const { sx, sy, tx, ty, sourcePos, targetPos } = getEdgeParams(
    sourceNode,
    targetNode,
    sourceHandleId,
    targetHandleId
  );

  const [edgePath, labelX, labelY] = getSmoothStepPath({
    sourceX: sx,
    sourceY: sy,
    sourcePosition: sourcePos,
    targetX: tx,
    targetY: ty,
    targetPosition: targetPos,
  });

  const onDeleteEdge = () => {
    // Route through deleteElements so the removal reaches the canvas'
    // onEdgesChange pipeline — a bare setEdges(filter) skipped the loop-
    // config cleanup (body_target/body_end/exit_target), so loop edges
    // resurrected from config on the next schema sync (QA 2026-07-19).
    void deleteElements({ edges: [{ id }] });
  };

  // Cycle edge style - dashed loop accent
  const edgeStyle = {
    stroke: "var(--edge-loop-stroke)",
    strokeWidth: 2,
    strokeDasharray: "6,4",
    ...style,
  };

  return (
    <g
      className="react-flow__edge-interaction react-flow__edge-loop-cycle"
      onMouseEnter={() => setIsHovered(true)}
      onMouseLeave={() => setIsHovered(false)}
    >
      {/* Invisible wider path for easier hover detection */}
      <path
        d={edgePath}
        fill="none"
        strokeWidth={20}
        stroke="transparent"
        style={{ cursor: "pointer" }}
      />
      {/* Main edge path - dashed for cycle */}
      <BaseEdge id={id} markerEnd={markerEnd} path={edgePath} style={edgeStyle} />
      {/* Flow dot: the cycle return is part of the loop's flowing circuit
          (body start + body end animate; the exit does not — QA 2026-07-19). */}
      <circle fill={LOOP_EDGE_COLOR} r="4">
        <animateMotion dur="1.5s" path={edgePath} repeatCount="indefinite" />
      </circle>
      {/* Minimal cycle indicator */}
      <EdgeLabelRenderer>
        <div
          className="nodrag nopan"
          style={{
            position: "absolute",
            transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)`,
            pointerEvents: "all",
          }}
          onMouseEnter={() => setIsHovered(true)}
          onMouseLeave={() => setIsHovered(false)}
        >
          <div
            className={cn(
              "flex items-center justify-center w-4 h-4 rounded-full bg-(--edge-loop-soft) text-(--edge-loop-stroke) shadow-xs cursor-pointer transition-colors duration-150",
              isHovered && "scale-125 shadow-md"
            )}
            title="Loop cycle"
          >
            <RefreshCw size={12} strokeWidth={1.5} aria-hidden="true" />
          </div>
          {/* Delete button on hover */}
          {isHovered && (
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                onDeleteEdge();
              }}
              aria-label="Delete edge"
              className="absolute left-full top-1/2 -translate-y-1/2 ml-1 flex items-center justify-center w-5 h-5 rounded-full
                bg-destructive text-destructive-foreground
                shadow-xs cursor-pointer border-0 transition-transform duration-150 hover:scale-110 focus-visible:scale-110"
              title="Delete"
            >
              <X size={12} strokeWidth={1.5} aria-hidden="true" />
            </button>
          )}
        </div>
      </EdgeLabelRenderer>
    </g>
  );
};

export const Edge = {
  Default,
  Temporary,
  Animated,
  Loop,
  LoopCycle,
};
