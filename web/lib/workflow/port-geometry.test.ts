import { readFileSync } from "node:fs";
import { describe, expect, test } from "bun:test";
import {
  MEMBER_NODE_WIDTH,
  NODE_WIDTH,
  sourcePortOffset,
  spreadOffset,
  targetPortOffset,
} from "./layout-geometry";

describe("spreadOffset", () => {
  test("centres a lone port", () => {
    expect(spreadOffset(0, 1, NODE_WIDTH)).toBe(125);
  });

  test("keeps a group symmetric about the middle", () => {
    const three = [0, 1, 2].map((i) => spreadOffset(i, 3, 240));
    expect(three).toEqual([60, 120, 180]);
    expect(three[1] - three[0]).toBe(three[2] - three[1]);
  });

  test("rounds half to even, as Python does", () => {
    // 250 * 1/4 = 62.5 → 62, not 63. Math.round would drift one pixel from the
    // layout engine here, which is the whole failure this mirror prevents.
    expect(spreadOffset(0, 3, NODE_WIDTH)).toBe(62);
    expect(spreadOffset(2, 3, NODE_WIDTH)).toBe(188);
  });
});

describe("vertical ports", () => {
  test("a lone input sits at the centre of the top edge, not 20px from the corner", () => {
    expect(targetPortOffset("in", { orientation: "vertical" })).toBe(125);
    expect(targetPortOffset("in", { orientation: "vertical", nodeWidth: MEMBER_NODE_WIDTH })).toBe(
      90,
    );
  });

  test("a vertical port does not move when the node's height changes", () => {
    const short = sourcePortOffset("out", 100, 0, { orientation: "vertical" });
    const tall = sourcePortOffset("out", 480, 0, { orientation: "vertical" });
    expect(short).toBe(tall);
    expect(short).toBe(125);
  });

  test("branch ports spread along the width instead of collapsing onto the centre", () => {
    const spread = [0, 1, 2].map((index) =>
      sourcePortOffset(`branch-${index}`, 200, index, {
        orientation: "vertical",
        portCount: 3,
      }),
    );
    expect(spread).toEqual([62, 125, 188]);
    expect(new Set(spread).size).toBe(3);
  });

  // Omitting portCount does not collapse the ports onto the centre — it walks
  // them off the end of the node, because each one is spread as if it were the
  // only port. This is the failure the renderer must keep preventing by passing
  // the real count.
  test("omitting portCount walks ports off the node", () => {
    const unbounded = [0, 1, 2].map((index) =>
      sourcePortOffset(`branch-${index}`, 200, index, { orientation: "vertical" }),
    );
    expect(unbounded).toEqual([125, 250, 375]);
    expect(unbounded.filter((offset) => offset > NODE_WIDTH)).toEqual([375]);
  });
});

describe("every port straddles its card edge by the same amount", () => {
  // ReactFlow centres a top/bottom handle exactly ON the boundary but a
  // left/right handle wherever the app nudges it. Measured: vertical ports sat
  // 2px further inside their card than horizontal ones until all four sides got
  // the same -2px. A port that does not sit where the card visually ends reads
  // as the ports not lining up.
  test("all four sides carry the same straddle offset", () => {
    const css = readFileSync(new URL("../../app/globals.css", import.meta.url), "utf8");
    const offsetFor = (side: "top" | "right" | "bottom" | "left") => {
      const rule = css.match(
        new RegExp(`\\.react-flow__handle-${side}\\s*\\{([^}]*)\\}`),
      )?.[1];
      return rule?.match(new RegExp(`${side}:\\s*(-?\\d+)px`))?.[1];
    };

    expect(offsetFor("left")).toBe("-2");
    expect(offsetFor("right")).toBe("-2");
    expect(offsetFor("top")).toBe("-2");
    expect(offsetFor("bottom")).toBe("-2");
  });
});

describe("handles must not animate their position", () => {
  // ReactFlow snapshots handle bounds once, on request. If the handle slides to
  // its new edge over 150ms, that snapshot catches it mid-flight and keeps the
  // wrong position — which detaches every edge on the node AND leaves its
  // connection snap zone on the old edge. Measured at 134px off before this.
  test("the handle transition does not include position or `all`", () => {
    const css = readFileSync(
      new URL("../../app/globals.css", import.meta.url),
      "utf8",
    );
    const rule = css.slice(css.indexOf(".react-flow__handle {"));
    const declaration = rule.slice(0, rule.indexOf("}"));
    const transition = declaration.match(/transition:([^;]+);/)?.[1] ?? "";

    expect(transition).not.toContain("all");
    for (const property of ["left", "top", "right", "bottom", "inset", "transform"]) {
      expect(transition).not.toContain(property);
    }
    expect(transition).toContain("border-color");
  });
});

describe("horizontal ports are unchanged", () => {
  test("keeps every pre-existing offset", () => {
    expect(targetPortOffset()).toBe(20);
    expect(sourcePortOffset("out", 240)).toBe(20);
    expect(sourcePortOffset("error", 240)).toBe(223);
    expect(sourcePortOffset("body", 240)).toBe(80);
    expect(sourcePortOffset("branch-2", 240, 2)).toBe(115);
  });

  test("a horizontal port still tracks the node's height for the error port only", () => {
    expect(sourcePortOffset("error", 100)).toBe(83);
    expect(sourcePortOffset("out", 100)).toBe(sourcePortOffset("out", 480));
  });
});
