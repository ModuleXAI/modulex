import type { EdgeCondition } from "@/lib/websocket/types";
import { normalizeOperator } from "@/lib/workflow/routing-node";

// Keyed by the canonical operator names (see CANONICAL_OPERATORS). The two
// legacy `*_or_equals` spellings are normalised into these before lookup.
const OPERATOR_TO_PYTHON: Record<string, (src: string, val: string) => string> = {
  equals: (s, v) => `state.get('${s}') == '${v}'`,
  not_equals: (s, v) => `state.get('${s}') != '${v}'`,
  greater_than: (s, v) => `int(state.get('${s}', 0)) > ${v}`,
  less_than: (s, v) => `int(state.get('${s}', 0)) < ${v}`,
  greater_than_or_equal: (s, v) => `int(state.get('${s}', 0)) >= ${v}`,
  less_than_or_equal: (s, v) => `int(state.get('${s}', 0)) <= ${v}`,
  contains: (s, v) => `'${v}' in str(state.get('${s}', ''))`,
  not_contains: (s, v) => `'${v}' not in str(state.get('${s}', ''))`,
  starts_with: (s, v) => `str(state.get('${s}', '')).startswith('${v}')`,
  ends_with: (s, v) => `str(state.get('${s}', '')).endswith('${v}')`,
  matches_regex: (s, v) => `bool(re.search(r'${v}', str(state.get('${s}', ''))))`,
  is_empty: (s) => `not state.get('${s}')`,
  is_not_empty: (s) => `bool(state.get('${s}'))`,
  is_true: (s) => `bool(state.get('${s}')) is True`,
  is_false: (s) => `bool(state.get('${s}')) is False`,
};

// Build a backend-compatible condition object from expression branches
export function buildExpressionCondition(
  expressionBranches: Array<{ id: string; source: string; operator: string; value: string; target: string }>,
  defaultTarget?: string,
  expression?: string,
): EdgeCondition {
  const branches = expressionBranches
    .filter(b => b.target)
    .map((b, i) => {
      // Extract node ID from {{reference}} syntax
      const sourceKey = b.source.replace(/^\{\{|\}\}$/g, '').trim();
      const operator = normalizeOperator(b.operator);
      const buildFn = OPERATOR_TO_PYTHON[operator];
      // An unknown operator used to fall through to a silent `==`, quietly
      // emitting a condition that means something else entirely. The operator
      // set is closed and the two legacy spellings normalise into it, so this
      // is unreachable for any operator the UI can produce.
      if (!buildFn) {
        throw new Error(`Unknown comparison operator: ${b.operator}`);
      }
      return {
        name: `condition_${i + 1}`,
        condition: buildFn(sourceKey, b.value),
        target: b.target,
      };
    });

  return {
    type: 'expression',
    ...(expression && { expression }),
    branches,
    default: defaultTarget || undefined,
  };
}

// Build a backend-compatible loop condition object
export function buildLoopCondition(loopConfig: Record<string, unknown>): EdgeCondition {
  return {
    type: 'loop',
    loop_config: loopConfig,
  };
}
