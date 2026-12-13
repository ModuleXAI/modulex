"use client";

import { useId } from "react";
import { useStore } from "@xyflow/react";

/**
 * Canvas dot grid with a dot at every cell corner AND every cell center,
 * drawn in ONE SVG <pattern> tile. Replaces the two stacked React Flow
 * <Background> layers that produced the same lattice: each Background
 * re-renders and re-rasterizes its pattern on every pan/zoom frame, so two
 * layers doubled the per-frame work (two store subscriptions + two
 * full-viewport SVG composites) and stuttered node drags/panning.
 *
 * Geometry mirrors RF's own Background exactly (pattern phase = viewport %
 * scaled gap; gap/size scale with zoom), and the `react-flow__background`
 * class supplies the native stacking (z -1, pointer-events none) plus the
 * token chain: surface via --xy-background-color → --canvas-bg, dot fill via
 * --xy-background-pattern-color → --canvas-dot. Light/dark ride the tokens.
 * The center dot sits at +half-gap in both axes and always fits inside the
 * tile (half-gap + dot-diameter < gap at every zoom), so nothing clips.
 */
export function CanvasDotsBackground({
  gap = 22,
  size = 1.8,
}: {
  gap?: number;
  size?: number;
}) {
  const patternId = useId();
  const transform = useStore((s) => s.transform);
  const zoom = transform[2];
  const scaledGap = gap * zoom || 1;
  const r = (size * zoom) / 2;
  const half = scaledGap / 2;
  const dotFill = { fill: "var(--xy-background-pattern-color)" } as const;

  return (
    <svg
      className="react-flow__background react-flow__container"
      data-testid="rf__dots-background"
      aria-hidden="true"
    >
      <pattern
        id={patternId}
        x={transform[0] % scaledGap}
        y={transform[1] % scaledGap}
        width={scaledGap}
        height={scaledGap}
        patternUnits="userSpaceOnUse"
      >
        <circle cx={r} cy={r} r={r} style={dotFill} />
        <circle cx={r + half} cy={r + half} r={r} style={dotFill} />
      </pattern>
      <rect x="0" y="0" width="100%" height="100%" fill={`url(#${patternId})`} />
    </svg>
  );
}
