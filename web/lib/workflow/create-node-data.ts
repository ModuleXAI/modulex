import type { BuilderDetailsResponse } from "@/lib/drafts/types";
import {
  authoredConditionType,
  authoredNodeType,
  getNodeTypeMeta,
} from "@/lib/workflow/node-type-meta";
import { nodeHandles } from "@/lib/workflow/node-capabilities";

// Default node.data shared by quick-add and the sidebar node list
// (components/sidebar/node-list-panel.tsx) so both creation paths produce the
// same config shape + handles. Integration/logic specifics are left empty for
// the user to fill via the inline control or inspector.

const EMPTY_TEMPLATES: Record<string, Record<string, unknown>> = {
  function: {
    nodeType: "function",
    function_config: { function_name: "", display_name: "Function", input_keys: [], parameters: {} },
  },
  transformer: {
    nodeType: "transformer",
    transformer_config: { type: "", display_name: "Transformer", source: "", operations: [] },
  },
  tool: {
    nodeType: "tool",
    tool_config: { tool: { integration_name: "", service_name: "" }, input_mapping: {} },
  },
  knowledge: {
    nodeType: "knowledge",
    knowledge_config: {
      credential_id: null,
      query: "",
      top_k: 5,
      min_score: 0.3,
      output_format: "context",
      include_metadata: true,
      include_source: true,
    },
  },
  guardrails: {
    nodeType: "guardrails",
    guardrails_config: {
      source: "",
      json_validation: { enabled: false },
      regex_validation: { enabled: false },
      pii_detection: { enabled: false },
      hallucination_check: { enabled: false },
      on_failure: "block",
    },
  },
  // The three routing types seed locally rather than through the served
  // `default_schema` fallback below, for two independent reasons: this build
  // ships against a backend that serves no entry for them at all, and the
  // `if_else` default_schema the split backend *will* serve has zero
  // expression_branches — the exact shape its own model rejects.
  if_else: {
    nodeType: "if_else",
    // At least one branch is mandatory: the backend rejects an if_else with no
    // expression_branches and no expression.
    if_else_config: {
      expression_branches: [{ id: "branch_1", source: "", operator: "equals", value: "", target: "" }],
      default_target: null,
      routes: {},
    },
  },
  llm_router: {
    nodeType: "llm_router",
    llm_router_config: {
      llm: { integration_name: "", provider_id: "", model_id: null },
      // At least one route is mandatory: the backend requires `routes` to be
      // non-empty, the same reason if_else seeds a branch. A seeded route also
      // means the node renders its handles (including `default`) from creation.
      routes: { option_1: "" },
      prompt_template: "",
      default_target: null,
    },
  },
  loop: {
    nodeType: "loop",
    loop_config: {
      loop_id: "",
      mode: "for",
      iterations: 5,
      iterations_ref: null,
      collection: null,
      condition: null,
      max_iterations: 100,
      exit_target: "",
      accumulate: true,
      accumulate_from: null,
    },
  },
};

// Rewrite a split routing template into the pre-split shape the currently
// deployed backend accepts. Only reached while AUTHOR_SPLIT_NODE_TYPES is
// false; the split shape above stays the single source of truth for defaults.
// Note the loop re-nesting: `loop_config` is flat post-split but lived one
// level deeper, inside conditional_config, before it.
function toLegacyConditionalData(
  paletteType: string,
  base: Record<string, unknown>
): Record<string, unknown> {
  const conditionType = authoredConditionType(paletteType);
  if (!conditionType) return base;

  if (paletteType === "loop") {
    return {
      nodeType: "conditional",
      conditional_config: { condition_type: "loop", loop_config: base.loop_config },
    };
  }

  const splitConfig = (base[`${paletteType}_config`] ?? {}) as Record<string, unknown>;
  return {
    nodeType: "conditional",
    conditional_config: { condition_type: conditionType, ...splitConfig },
  };
}

// Types whose default config is seeded locally and therefore need no served
// schema to be creatable. Exported so the sidebar palette can't drift from it.
export const LOCAL_TEMPLATE_TYPES: ReadonlySet<string> = new Set(Object.keys(EMPTY_TEMPLATES));

export function createDefaultNodeData(
  type: string,
  builderDetails: BuilderDetailsResponse | null
): Record<string, unknown> {
  const meta = getNodeTypeMeta(type);
  // llm / agent carry a backend default_schema; everything else uses the empty
  // template above.
  const definition = (
    builderDetails?.node_types as Record<string, import("@/lib/drafts/types").NodeTypeBase | undefined> | undefined
  )?.[type];
  const schema = definition?.default_schema;
  const template = structuredClone(EMPTY_TEMPLATES[type] ?? schema ?? { nodeType: type });
  const base = toLegacyConditionalData(type, template);

  return {
    ...base,
    // The literal type this node is saved as — `conditional` for the routing
    // types until the backend learns the split ones. The label/description
    // still come from the palette entry the user actually picked.
    nodeType: authoredNodeType(type),
    label: definition?.label || meta.label,
    description: definition?.description || meta.description,
    handles: nodeHandles(type, definition),
    port_orientation: "horizontal",
  };
}

export function nodeConfigForSync(data: Record<string, unknown>): Record<string, unknown> {
  return Object.fromEntries(
    Object.entries(data).filter(([key, value]) => key.endsWith("_config") && value !== undefined),
  );
}
