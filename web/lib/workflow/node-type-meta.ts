import {
  Bot,
  Cpu,
  Wrench,
  Code,
  ArrowRightLeft,
  GitBranch,
  Split,
  Repeat,
  Network,
  Pause,
  Shield,
  Database,
  FileText,
  Play,
  Square,
  Boxes,
  Sparkles,
  ChevronRight,
  Diamond,
  Check,
  StickyNote,
  Send,
  Gauge,
  Timer,
  BrainCircuit,
  Workflow as WorkflowIcon,
  MousePointerClick,
  CalendarClock,
  Webhook,
  Braces,
  type LucideIcon,
} from "lucide-react";
import {
  nodeCategoryHex,
  nodeCategoryFamily,
  type NodeCategory,
  type NodeTypeFamily,
} from "@/lib/node-colors";

export interface NodeTypeMeta {
  type: string;
  label: string;
  category: NodeCategory;
  family: NodeTypeFamily;
  icon: LucideIcon;
  // Glyph inside the file-tab type badge (light: white glyph in a colored
  // disc; dark: bare colored glyph — per the sampled badge anatomy).
  badgeIcon: LucideIcon;
  description: string;
}

const FAMILY_BADGE_ICON: Record<NodeTypeFamily, LucideIcon> = {
  trigger: ChevronRight,
  action: Play,
  logic: Diamond,
  output: Check,
  neutral: Diamond,
};

// Canonical type → { family, icon, label } map for the workflow canvas.
// Color always flows from the family vars (lib/node-colors.ts); this module
// owns the icon + human label so the node header, the type badge, the
// quick-add picker, and the start/end nodes share one source.
export const NODE_TYPE_META: Record<string, NodeTypeMeta> = {
  llm: { type: "llm", label: "LLM", category: "llm", family: "action", icon: Bot, badgeIcon: Sparkles, description: "Generate text with a language model" },
  agent: { type: "agent", label: "Agent", category: "agent", family: "action", icon: Cpu, badgeIcon: Sparkles, description: "Reason and act with tools" },
  tool: { type: "tool", label: "Tool", category: "tool", family: "action", icon: Wrench, badgeIcon: Play, description: "Call an integration action" },
  knowledge: { type: "knowledge", label: "Knowledge", category: "knowledge", family: "action", icon: Database, badgeIcon: Play, description: "Retrieve from your knowledge bases" },
  files: { type: "files", label: "Files", category: "files", family: "action", icon: FileText, badgeIcon: Play, description: "Read, create, or append to your organization's files" },
  workflow: { type: "workflow", label: "Sub-workflow", category: "workflow", family: "action", icon: WorkflowIcon, badgeIcon: Play, description: "Run a deployed workflow as a single step" },
  memory: { type: "memory", label: "Memory", category: "memory", family: "action", icon: BrainCircuit, badgeIcon: Play, description: "Remember something across runs" },
  function: { type: "function", label: "Function", category: "function", family: "logic", icon: Code, badgeIcon: Diamond, description: "Run a built-in function" },
  transformer: { type: "transformer", label: "Transformer", category: "transformer", family: "logic", icon: ArrowRightLeft, badgeIcon: Diamond, description: "Reshape data between nodes" },
  if_else: { type: "if_else", label: "If / Else", category: "if_else", family: "logic", icon: GitBranch, badgeIcon: Diamond, description: "Branch on a condition" },
  llm_router: { type: "llm_router", label: "LLM Router", category: "llm_router", family: "logic", icon: Split, badgeIcon: Diamond, description: "Let a model pick the branch" },
  loop: { type: "loop", label: "Loop", category: "loop", family: "logic", icon: Repeat, badgeIcon: Diamond, description: "Repeat the same body in sequence" },
  // Retired types. Kept so a not-yet-migrated node renders as itself instead of
  // falling back to FALLBACK_META. Never offered in the palette.
  conditional: { type: "conditional", label: "Conditional (legacy)", category: "conditional", family: "logic", icon: GitBranch, badgeIcon: Diamond, description: "Branch on a condition" },
  parallel: { type: "parallel", label: "Parallel (removed)", category: "parallel", family: "logic", icon: Network, badgeIcon: Diamond, description: "Removed — use Loop in foreach mode with parallel enabled" },
  interrupt: { type: "interrupt", label: "Interrupt", category: "interrupt", family: "logic", icon: Pause, badgeIcon: Diamond, description: "Pause for human input" },
  guardrails: { type: "guardrails", label: "Guardrails", category: "guardrails", family: "logic", icon: Shield, badgeIcon: Diamond, description: "Validate inputs and outputs" },
  evaluator: { type: "evaluator", label: "Evaluator", category: "evaluator", family: "logic", icon: Gauge, badgeIcon: Diamond, description: "Score something against named criteria" },
  wait: { type: "wait", label: "Wait", category: "wait", family: "logic", icon: Timer, badgeIcon: Diamond, description: "Pause before continuing" },
  note: { type: "note", label: "Note", category: "note", family: "neutral", icon: StickyNote, badgeIcon: Diamond, description: "Pin a comment to the canvas" },
  response: { type: "response", label: "Response", category: "response", family: "output", icon: Send, badgeIcon: Check, description: "Declare what this workflow returns" },
  manual_trigger: { type: "manual_trigger", label: "Manual", category: "manual_trigger", family: "trigger", icon: MousePointerClick, badgeIcon: ChevronRight, description: "Start a run by hand" },
  schedule_trigger: { type: "schedule_trigger", label: "Schedule", category: "schedule_trigger", family: "trigger", icon: CalendarClock, badgeIcon: ChevronRight, description: "Start a run on a timer" },
  webhook_trigger: { type: "webhook_trigger", label: "Webhook", category: "webhook_trigger", family: "trigger", icon: Webhook, badgeIcon: ChevronRight, description: "Start a run from an inbound webhook" },
  api_trigger: { type: "api_trigger", label: "API", category: "api_trigger", family: "trigger", icon: Braces, badgeIcon: ChevronRight, description: "Start a run from the deployment API" },
  start: { type: "start", label: "Trigger", category: "unknown", family: "trigger", icon: Play, badgeIcon: ChevronRight, description: "Workflow entry point" },
  end: { type: "end", label: "Output", category: "unknown", family: "output", icon: Square, badgeIcon: Check, description: "Workflow exit point" },
};

const FALLBACK_META: NodeTypeMeta = {
  type: "unknown",
  label: "Node",
  category: "unknown",
  family: "neutral",
  icon: Boxes,
  badgeIcon: FAMILY_BADGE_ICON.neutral,
  description: "",
};

export function getNodeTypeMeta(type?: string | null): NodeTypeMeta {
  return (type && NODE_TYPE_META[type]) || FALLBACK_META;
}

export function nodeFamilyForType(type?: string | null): NodeTypeFamily {
  const meta = getNodeTypeMeta(type);
  return meta.family ?? nodeCategoryFamily[meta.category];
}

// Accent color string (CSS var) for a node type, from the family palette.
export function nodeAccentHex(type?: string | null): string {
  return nodeCategoryHex[getNodeTypeMeta(type).category];
}

// Types offered in the quick-add picker, in presentation order (most-used first).
// start/end are lifecycle nodes placed automatically, not quick-added.
// `conditional` and `parallel` are deliberately absent — readable, not creatable.
export const ADDABLE_NODE_TYPES: readonly string[] = [
  "llm",
  "agent",
  "tool",
  "knowledge",
  "files",
  "function",
  "transformer",
  "if_else",
  "llm_router",
  "loop",
  "interrupt",
  "guardrails",
  "evaluator",
  "wait",
  "memory",
  "workflow",
  "response",
  "note",
  "manual_trigger",
  "schedule_trigger",
  "webhook_trigger",
  "api_trigger",
];

// The backend-native routing and container types are authored directly. The
// legacy mapping below remains read-compatible for stored conditional nodes.
export const AUTHOR_SPLIT_NODE_TYPES = true;

// Palette type → the pre-split (`conditional_config.condition_type`) value it
// is authored as while AUTHOR_SPLIT_NODE_TYPES is false.
const LEGACY_CONDITION_TYPE: Record<string, string> = {
  if_else: "expression",
  llm_router: "llm",
  loop: "loop",
};

/**
 * The `type` actually written to the workflow schema for a palette selection.
 * Identity for everything except the three split routing types, which are
 * downgraded to `conditional` until the backend understands them.
 */
export function authoredNodeType(paletteType: string): string {
  if (AUTHOR_SPLIT_NODE_TYPES) return paletteType;
  return paletteType in LEGACY_CONDITION_TYPE ? "conditional" : paletteType;
}

/** The `condition_type` a downgraded node must carry, or null if not downgraded. */
export function authoredConditionType(paletteType: string): string | null {
  if (AUTHOR_SPLIT_NODE_TYPES) return null;
  return LEGACY_CONDITION_TYPE[paletteType] ?? null;
}

/**
 * The palette list minus anything the backend has marked deprecated. During
 * the migration window the served catalog carries both the three split routing
 * types and the old `conditional` entry; honouring the flag means a type
 * retired server-side leaves the palette without a frontend release.
 */
export function addableNodeTypes(
  builderDetails?: { node_types?: unknown } | null
): readonly string[] {
  const nodeTypes = builderDetails?.node_types as
    | Record<string, { deprecated?: boolean } | undefined>
    | undefined;
  if (!nodeTypes) return ADDABLE_NODE_TYPES;
  return ADDABLE_NODE_TYPES.filter((type) => !nodeTypes[type]?.deprecated);
}
