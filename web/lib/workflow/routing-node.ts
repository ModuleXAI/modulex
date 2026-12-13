// Routing nodes: `if_else`, `llm_router`, `loop` — the three first-class types
// that replaced the single `conditional` node discriminated by
// `conditional_config.condition_type`.
//
// The backend keeps `conditional` alive as a deprecated alias for one deploy
// cycle, so every reader here has to answer for four types at once. Callers
// must go through these helpers rather than testing `node.type === "..."`,
// because a node's routing config lives under a different key per type and
// arrives in three different shapes (see `readRoutingConfig`).

import type { ConditionOperatorDefinition, LoopConfig } from "@/lib/drafts/types";

export const IF_ELSE = "if_else";
export const LLM_ROUTER = "llm_router";
export const LOOP = "loop";
/** @deprecated Pre-split type. Read-only — never authored. */
export const LEGACY_CONDITIONAL = "conditional";

/** The three split types, in palette order. */
export const SPLIT_ROUTING_TYPES = [IF_ELSE, LLM_ROUTER, LOOP] as const;

export const ROUTING_CONFIG_KEYS = [
  "if_else_config",
  "llm_router_config",
  "loop_config",
] as const;

/**
 * Which config key holds a node's routing configuration. Pre-split nodes keep
 * `conditional_config`; each replacement type owns its own key. Returned as a
 * key rather than a value so callers can read from `node.config`, `node.data`
 * or the node root — all three shapes are in play (WS sends flat, REST sends
 * nested, ReactFlow keeps it on `node.data`).
 */
export function routingConfigKey(type?: string | null): string | null {
  switch (type) {
    case IF_ELSE:
      return "if_else_config";
    case LLM_ROUTER:
      return "llm_router_config";
    case LOOP:
      return "loop_config";
    case LEGACY_CONDITIONAL:
      return "conditional_config";
    default:
      return null;
  }
}

export function isRoutingType(type?: string | null): boolean {
  return routingConfigKey(type) !== null;
}

/**
 * Does this node route by named source handles (`condition_1`, `default`, a
 * route key…)? True for `if_else` and `llm_router`, and for a legacy
 * `conditional` that is not in loop mode.
 *
 * The legacy arm needs the config: a pre-split node's behaviour is carried by
 * `condition_type`, not by its type. Omit `config` only when the node is known
 * to be post-split.
 */
export function isBranchRoutingType(
  type?: string | null,
  config?: Record<string, any> | null
): boolean {
  if (type === IF_ELSE || type === LLM_ROUTER) return true;
  if (type === LEGACY_CONDITIONAL) return config?.condition_type !== "loop";
  return false;
}

/** Loop node — the new `loop` type, or a legacy `conditional` in loop mode. */
export function isLoopType(
  type?: string | null,
  config?: Record<string, any> | null
): boolean {
  if (type === LOOP) return true;
  if (type === LEGACY_CONDITIONAL) return config?.condition_type === "loop";
  return false;
}

/**
 * The type a routing node should be PRESENTED as: identity for everything
 * except a pre-split `conditional`, which presents as the split type its
 * `condition_type` corresponds to.
 *
 * Display and inspector selection ONLY. The type written to the payload is
 * `authoredNodeType()`'s answer and stays `conditional` until the backend
 * learns the split ones — a node presented as "LLM Router" is still
 * serialised as `conditional` + `condition_type: "llm"`.
 *
 * The flag-off window spans four deploys plus a data migration, so users live
 * here for a while: a node picked by behaviour has to read as that behaviour,
 * and must not offer a condition-type picker inviting them to change it.
 */
export function effectiveRoutingType(
  type?: string | null,
  config?: Record<string, any> | null
): string | undefined {
  if (type !== LEGACY_CONDITIONAL) return type ?? undefined;
  switch (config?.condition_type) {
    case "llm":
      return LLM_ROUTER;
    case "loop":
      return LOOP;
    // An absent condition_type has always meant `expression`.
    default:
      return IF_ELSE;
  }
}

type NodeLike = {
  type?: string | null;
  data?: Record<string, any> | null;
  config?: Record<string, any> | null;
} & Record<string, any>;

/** The node's own type, preferring the ReactFlow `data.nodeType` when present. */
export function nodeTypeOf(node?: NodeLike | null): string | undefined {
  return (node?.data?.nodeType as string | undefined) ?? node?.type ?? undefined;
}

/** `effectiveRoutingType` for a whole node, from any of the three shapes. */
export function effectiveRoutingTypeOf(node?: NodeLike | null): string | undefined {
  const type = nodeTypeOf(node);
  return effectiveRoutingType(type, readRoutingConfig(node, type));
}

/**
 * Read a routing node's config off whichever shape it arrived in:
 * `node.data` (ReactFlow), `node.config` (REST) or the node root (WebSocket).
 */
export function readRoutingConfig(
  node?: NodeLike | null,
  type?: string | null
): Record<string, any> | undefined {
  if (!node) return undefined;
  const key = routingConfigKey(type ?? nodeTypeOf(node));
  if (!key) return undefined;
  return node.data?.[key] ?? node.config?.[key] ?? node[key];
}

/**
 * The flat LoopConfig for a loop node, from either shape.
 *
 * Post-split, `loop_config` **is** the LoopConfig. Pre-split it was nested one
 * level deeper, inside `conditional_config`. `?.loop_config?.loop_config` is
 * always a bug — this helper is the only place that nesting is unwrapped.
 */
export function loopConfigOf(node?: NodeLike | null): Partial<LoopConfig> | undefined {
  if (!node) return undefined;
  const type = nodeTypeOf(node);
  if (type === LOOP) {
    return readRoutingConfig(node, LOOP) as Partial<LoopConfig> | undefined;
  }
  if (type === LEGACY_CONDITIONAL) {
    const legacy = readRoutingConfig(node, LEGACY_CONDITIONAL);
    return legacy?.loop_config as Partial<LoopConfig> | undefined;
  }
  return undefined;
}

/**
 * The node-data patch that merges `updates` into a node's routing config,
 * under whichever key that node's type owns. Spreading the existing config
 * preserves a legacy node's `condition_type`.
 */
export function routingConfigPatch(
  type: string | null | undefined,
  existingConfig: Record<string, any> | null | undefined,
  updates: Record<string, any>
): Record<string, any> {
  const key = routingConfigKey(type);
  if (!key) return {};
  return { [key]: { ...(existingConfig || {}), ...updates } };
}

/**
 * The node-data patch that stores a LoopConfig at the right depth: flat under
 * `loop_config` for a `loop` node, nested inside `conditional_config` for a
 * pre-split one.
 */
export function loopConfigPatch(
  type: string | null | undefined,
  existingConfig: Record<string, any> | null | undefined,
  loopConfig: Record<string, any>
): Record<string, any> {
  if (type === LOOP) return { loop_config: loopConfig };
  if (type === LEGACY_CONDITIONAL) {
    return { conditional_config: { ...(existingConfig || {}), loop_config: loopConfig } };
  }
  return {};
}

/** The `routes` map ({handle → target node id}) for a branch-routing node. */
export function routesOf(node?: NodeLike | null): Record<string, string> {
  const config = readRoutingConfig(node);
  return (config?.routes as Record<string, string> | undefined) ?? {};
}

// ── Route keys ──────────────────────────────────────────────────────────────

/**
 * `/` and `~` are the two characters JSON Pointer escapes, and a route key
 * becomes a path segment in the RFC 6902 patches the realtime layer emits
 * (`/nodes/3/config/llm_router_config/routes/<key>`). Escaping cannot be made
 * safe from one side — the patch library unescapes `~0`/`~1` while the
 * in-memory applier splits on `/` and does not — so the two disagree about
 * which field changed and every peer shows an edit the database refused. The
 * backend rejects these keys; this mirrors it so the value never gets that far.
 *
 * A route key is also a canvas handle id, where `/` is its own problem.
 *
 * Nothing else is restricted: route keys are matched against free-text model
 * output, so spaces, non-ASCII, punctuation and mixed case all stay legal.
 */
const FORBIDDEN_ROUTE_KEY_CHARS = /[/~]/;

export function hasForbiddenRouteKeyChar(key: string): boolean {
  return FORBIDDEN_ROUTE_KEY_CHARS.test(key);
}

/**
 * Why this route name cannot be committed, or null if it can.
 *
 * The duplicate and empty checks are not backend rules — they guard the write
 * itself. `routes` is a plain map, so committing a name that already exists
 * silently destroys the other route, and committing "" creates a blank key.
 * Both are reachable mid-typing on the way to a legitimate name.
 */
export function routeKeyError(name: string, otherNames: string[] = []): string | null {
  if (!name.trim()) return "Route name can't be empty.";
  if (hasForbiddenRouteKeyChar(name)) return "Route names can't contain / or ~.";
  if (otherNames.includes(name)) return 'That route name is already used.';
  return null;
}

// ── Comparison operators ────────────────────────────────────────────────────

export type ComparisonOperator = ConditionOperatorDefinition;

/**
 * The canonical 15, matching `ComparisonOperator` in the backend's
 * `workflow_schemas.py`. Served at `node_types.if_else.condition_operators`
 * from PR-1 onward; this list is the fallback for a backend that predates it
 * (and the floor if the served list ever goes missing).
 */
export const CANONICAL_OPERATORS: ComparisonOperator[] = [
  { value: "equals", label: "Equals" },
  { value: "not_equals", label: "Not equals" },
  { value: "contains", label: "Contains" },
  { value: "not_contains", label: "Not contains" },
  { value: "greater_than", label: "Greater than" },
  { value: "less_than", label: "Less than" },
  { value: "greater_than_or_equal", label: "Greater than or equal" },
  { value: "less_than_or_equal", label: "Less than or equal" },
  { value: "starts_with", label: "Starts with" },
  { value: "ends_with", label: "Ends with" },
  { value: "matches_regex", label: "Matches regex" },
  { value: "is_empty", label: "Is empty", unary: true },
  { value: "is_not_empty", label: "Is not empty", unary: true },
  { value: "is_true", label: "Is true", unary: true },
  { value: "is_false", label: "Is false", unary: true },
];

/** Operators that take no right-hand value. */
export const UNARY_OPERATORS: string[] = CANONICAL_OPERATORS.filter((o) => o.unary).map(
  (o) => o.value
);

// Pre-split spellings. The backend still accepts and normalises them so stored
// graphs keep working, but the UI must emit the canonical name from now on —
// and a stored branch carrying one has to resolve to a real dropdown entry.
const LEGACY_OPERATOR_ALIASES: Record<string, string> = {
  greater_than_or_equals: "greater_than_or_equal",
  less_than_or_equals: "less_than_or_equal",
};

export function normalizeOperator(operator?: string | null): string {
  if (!operator) return "equals";
  return LEGACY_OPERATOR_ALIASES[operator] ?? operator;
}

export function isUnaryOperator(operator?: string | null): boolean {
  return UNARY_OPERATORS.includes(normalizeOperator(operator));
}
