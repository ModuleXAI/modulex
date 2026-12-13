import { describe, expect, test } from "bun:test";
import {
  containerSizeFromMembers,
  deriveContainerSizes,
  memberHeight,
} from "./container-size";

type Member = Parameters<typeof containerSizeFromMembers>[0][number];

function member(y: number, overrides: Partial<Member> = {}): Member {
  return { type: "llm", x: 90, y, ...overrides };
}

describe("containerSizeFromMembers", () => {
  test("sizes the box reported from the real three-member parallel", () => {
    expect(containerSizeFromMembers([member(50), member(230), member(410)])).toEqual({
      width: 400,
      height: 560,
    });
  });

  test("keeps the minimum for a container holding nothing", () => {
    expect(containerSizeFromMembers([])).toEqual({ width: 400, height: 200 });
  });

  test("grows past the minimum width once a member reaches far enough right", () => {
    expect(containerSizeFromMembers([member(50, { x: 400 })])).toEqual({
      width: 670,
      height: 200,
    });
  });

  test("uses a persisted render_height over the compact estimate", () => {
    expect(containerSizeFromMembers([member(410, { render_height: 240 })]).height).toBe(700);
  });

  test("counts a short render_height as the minimum node height", () => {
    expect(containerSizeFromMembers([member(410, { render_height: 60 })]).height).toBe(560);
  });

  test("ignores a note, which the backend layout never graphs", () => {
    expect(containerSizeFromMembers([member(50), member(410, { type: "note" })])).toEqual({
      width: 400,
      height: 200,
    });
  });
});

describe("memberHeight", () => {
  test("estimates a member as a compact card with no config rows", () => {
    expect(memberHeight({ render_height: null })).toBe(100);
    expect(memberHeight({ render_height: 0 })).toBe(100);
  });
});

describe("deriveContainerSizes", () => {
  test("sizes every container from the members that name it as parent", () => {
    const sizes = deriveContainerSizes([
      { id: "p", type: "loop", x: 0, y: 0 },
      { id: "l", type: "loop", x: 900, y: 0 },
      { id: "a", type: "llm", x: 90, y: 50, parent_id: "p" },
      { id: "b", type: "llm", x: 90, y: 230, parent_id: "p" },
      { id: "c", type: "llm", x: 90, y: 410, parent_id: "p" },
      { id: "d", type: "llm", x: 90, y: 50, parent_id: "l" },
      { id: "e", type: "llm", x: 90, y: 900 },
    ] as Parameters<typeof deriveContainerSizes>[0]);

    expect(sizes).toEqual({
      p: { width: 400, height: 560 },
      l: { width: 400, height: 200 },
    });
  });
});
