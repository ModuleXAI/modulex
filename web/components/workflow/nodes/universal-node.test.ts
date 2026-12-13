import { describe, expect, test } from "bun:test";
import { nodeCardPresentation } from "./universal-node";

describe("universal node density", () => {
  test("uses the compact member presentation only for parented node details and width", () => {
    expect(nodeCardPresentation(undefined, false)).toEqual({
      isContainerMember: false,
      usesCompactChrome: false,
      showsDetails: true,
      width: 250,
    });
    expect(nodeCardPresentation(undefined, true)).toEqual({
      isContainerMember: false,
      usesCompactChrome: true,
      showsDetails: true,
      width: 250,
    });
    expect(nodeCardPresentation("loop", false)).toEqual({
      isContainerMember: true,
      usesCompactChrome: true,
      showsDetails: false,
      width: 180,
    });
    expect(nodeCardPresentation("", false)).toEqual({
      isContainerMember: false,
      usesCompactChrome: false,
      showsDetails: true,
      width: 250,
    });
  });
});
