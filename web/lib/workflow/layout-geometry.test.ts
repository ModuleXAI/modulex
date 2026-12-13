// Modified for the self-hosted version of ModuleX.
import { existsSync, readFileSync } from "node:fs";
import { describe, expect, test } from "bun:test";
import * as frontendGeometry from "./layout-geometry";

type GeometryValue = number | string | string[];

const BACKEND_GEOMETRY = new URL(
  "../../../py/app/services/workflow_layout_geometry.py",
  import.meta.url,
);

function normalizeFrontendValue(value: unknown): GeometryValue {
  if (typeof value === "number" || typeof value === "string") return value;
  if (value instanceof Set) return [...value].map(String).sort();
  return String(value);
}

function frontendConstants(): Map<string, GeometryValue> {
  return new Map(
    Object.entries(frontendGeometry)
      .filter(([name]) => /^[A-Z][A-Z0-9_]*$/.test(name))
      .map(([name, value]) => [name, normalizeFrontendValue(value)]),
  );
}

function backendConstants(): Map<string, GeometryValue> | null {
  if (!existsSync(BACKEND_GEOMETRY)) return null;

  const source = readFileSync(BACKEND_GEOMETRY, "utf8");
  const constants = new Map<string, GeometryValue>();
  for (const [, name, rawValue] of source.matchAll(
    /^([A-Z][A-Z0-9_]*)\s*=\s*(.+)$/gm,
  )) {
    const value = rawValue.trim();
    if (/^-?\d+(?:\.\d+)?$/.test(value)) {
      constants.set(name, Number(value));
      continue;
    }

    const frozenSet = value.match(/^frozenset\(\{(.*)\}\)$/);
    if (frozenSet) {
      constants.set(
        name,
        [...frozenSet[1].matchAll(/["']([^"']+)["']/g)]
          .map((match) => match[1])
          .sort(),
      );
      continue;
    }

    const quoted = value.match(/^["'](.*)["']$/);
    constants.set(name, quoted ? quoted[1] : value);
  }
  return constants.size ? constants : null;
}

describe("workflow layout geometry contract", () => {
  const backend = backendConstants();
  const frontend = frontendConstants();
  if (!backend) throw new Error("Missing Python layout constants")

  test("exports every backend geometry constant", () => {
    const missing = [...backend!.keys()].filter((name) => !frontend.has(name));
    expect(missing).toEqual([]);
  });

  test("agrees with the backend geometry values", () => {
    const disagreements = [...backend!.entries()]
      .filter(([name, value]) => frontend.has(name) && JSON.stringify(frontend.get(name)) !== JSON.stringify(value))
      .map(([name, value]) => `${name}: backend=${JSON.stringify(value)} ui=${JSON.stringify(frontend.get(name))}`);

    expect(disagreements).toEqual([]);
  });

  test("exports no geometry constant the backend does not have", () => {
    const extra = [...frontend.keys()].filter((name) => !backend!.has(name));
    expect(extra).toEqual([]);
  });

  test("uses the rendered height for the error port", () => {
    expect(frontendGeometry.sourcePortOffset("error", 240)).toBe(223);
    expect(frontendGeometry.sourcePortOffset("body", 240)).toBe(80);
    expect(frontendGeometry.sourcePortOffset("branch-2", 240, 2)).toBe(115);
    expect(frontendGeometry.sourcePortOffset("out", 240)).toBe(20);
    expect(frontendGeometry.targetPortOffset()).toBe(20);
  });

  test("mirrors the backend height estimate bounds", () => {
    expect(frontendGeometry.estimateHeight(0)).toBe(100);
    expect(frontendGeometry.estimateHeight(2)).toBe(150);
    expect(frontendGeometry.estimateHeight(100)).toBe(350);
  });
});
