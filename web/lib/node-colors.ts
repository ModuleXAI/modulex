// Workflow node color language (new_design_samples/, 2026-07): four type
// families — trigger (blue), action (gold), logic (violet — re-derived
// chromatic 2026-07-18, formerly the sampled gray), output (green) — with
// values held in themed CSS vars (--nt-*) in app/globals.css. This
// supersedes the former per-type neon hues (llm blue / agent purple / tool
// green / …); node identity is carried by logo + name. Family color appears
// in EVERY canvas type badge (all-badges-colored ruling, 2026-07-18) and in
// the pickers/discs; the sidebar node list is the one family-color-free
// surface (neutral ink). Loop edges keep the retired grays via the frozen
// --edge-loop-* literals. Keys are preserved so existing consumers keep
// compiling and inherit the new palette.

export type NodeCategory =
  | 'llm'
  | 'agent'
  | 'subagent'
  | 'tool'
  | 'tool_cluster'
  | 'function'
  | 'transformer'
  | 'if_else'
  | 'llm_router'
  | 'loop'
  | 'parallel'
  | 'conditional'
  | 'interrupt'
  | 'guardrails'
  | 'knowledge'
  | 'files'
  | 'workflow'
  | 'manual_trigger'
  | 'schedule_trigger'
  | 'webhook_trigger'
  | 'api_trigger'
  | 'evaluator'
  | 'wait'
  | 'memory'
  | 'note'
  | 'response'
  | 'unknown'

export type NodeTypeFamily = 'trigger' | 'action' | 'logic' | 'output' | 'neutral'

export const nodeCategoryFamily: Record<NodeCategory, NodeTypeFamily> = {
  llm: 'action',
  agent: 'action',
  subagent: 'action',
  tool: 'action',
  tool_cluster: 'action',
  knowledge: 'action',
  files: 'action',
  workflow: 'action',
  memory: 'action',
  manual_trigger: 'trigger',
  schedule_trigger: 'trigger',
  webhook_trigger: 'trigger',
  api_trigger: 'trigger',
  function: 'logic',
  transformer: 'logic',
  if_else: 'logic',
  llm_router: 'logic',
  loop: 'logic',
  parallel: 'logic',
  conditional: 'logic',
  interrupt: 'logic',
  guardrails: 'logic',
  evaluator: 'logic',
  wait: 'logic',
  note: 'neutral',
  response: 'output',
  unknown: 'neutral'
}

export interface NodeFamilyColor {
  bg: string
  fg: string
  disc: string
}

export const nodeFamilyVars: Record<NodeTypeFamily, NodeFamilyColor> = {
  trigger: { bg: 'var(--nt-trigger-bg)', fg: 'var(--nt-trigger-fg)', disc: 'var(--nt-trigger-disc)' },
  action: { bg: 'var(--nt-action-bg)', fg: 'var(--nt-action-fg)', disc: 'var(--nt-action-disc)' },
  logic: { bg: 'var(--nt-logic-bg)', fg: 'var(--nt-logic-fg)', disc: 'var(--nt-logic-disc)' },
  output: { bg: 'var(--nt-output-bg)', fg: 'var(--nt-output-fg)', disc: 'var(--nt-output-disc)' },
  neutral: { bg: 'var(--status-neutral-0)', fg: 'var(--status-neutral-1)', disc: 'var(--status-neutral-1)' }
}

export interface NodeCategoryClass {
  text: string
  bg: string
  border: string
}

const familyClass: Record<NodeTypeFamily, NodeCategoryClass> = {
  trigger: {
    text: 'text-(--nt-trigger-fg)',
    bg: 'bg-(--nt-trigger-bg)',
    border: 'border-(--nt-trigger-fg)/25'
  },
  action: {
    text: 'text-(--nt-action-fg)',
    bg: 'bg-(--nt-action-bg)',
    border: 'border-(--nt-action-fg)/25'
  },
  logic: {
    text: 'text-(--nt-logic-fg)',
    bg: 'bg-(--nt-logic-bg)',
    border: 'border-(--nt-logic-fg)/25'
  },
  output: {
    text: 'text-(--nt-output-fg)',
    bg: 'bg-(--nt-output-bg)',
    border: 'border-(--nt-output-fg)/25'
  },
  neutral: {
    text: 'text-muted-foreground',
    bg: 'bg-muted',
    border: 'border-border'
  }
}

export const nodeCategoryClass: Record<NodeCategory, NodeCategoryClass> = {
  llm: familyClass.action,
  agent: familyClass.action,
  subagent: familyClass.action,
  tool: familyClass.action,
  tool_cluster: familyClass.action,
  knowledge: familyClass.action,
  files: familyClass.action,
  workflow: familyClass.action,
  memory: familyClass.action,
  manual_trigger: familyClass.trigger,
  schedule_trigger: familyClass.trigger,
  webhook_trigger: familyClass.trigger,
  api_trigger: familyClass.trigger,
  function: familyClass.logic,
  transformer: familyClass.logic,
  if_else: familyClass.logic,
  llm_router: familyClass.logic,
  loop: familyClass.logic,
  parallel: familyClass.logic,
  conditional: familyClass.logic,
  interrupt: familyClass.logic,
  guardrails: familyClass.logic,
  evaluator: familyClass.logic,
  wait: familyClass.logic,
  note: familyClass.neutral,
  response: familyClass.output,
  unknown: familyClass.neutral
}

// CSS-var color strings for React Flow inline style/stroke props (theme-aware
// at paint time, unlike literal hex).
export const nodeCategoryHex: Record<NodeCategory, string> = {
  llm: nodeFamilyVars.action.fg,
  agent: nodeFamilyVars.action.fg,
  subagent: nodeFamilyVars.action.fg,
  tool: nodeFamilyVars.action.fg,
  tool_cluster: nodeFamilyVars.action.fg,
  knowledge: nodeFamilyVars.action.fg,
  files: nodeFamilyVars.action.fg,
  workflow: nodeFamilyVars.action.fg,
  memory: nodeFamilyVars.action.fg,
  manual_trigger: nodeFamilyVars.trigger.fg,
  schedule_trigger: nodeFamilyVars.trigger.fg,
  webhook_trigger: nodeFamilyVars.trigger.fg,
  api_trigger: nodeFamilyVars.trigger.fg,
  function: nodeFamilyVars.logic.fg,
  transformer: nodeFamilyVars.logic.fg,
  if_else: nodeFamilyVars.logic.fg,
  llm_router: nodeFamilyVars.logic.fg,
  loop: nodeFamilyVars.logic.fg,
  parallel: nodeFamilyVars.logic.fg,
  conditional: nodeFamilyVars.logic.fg,
  interrupt: nodeFamilyVars.logic.fg,
  guardrails: nodeFamilyVars.logic.fg,
  evaluator: nodeFamilyVars.logic.fg,
  wait: nodeFamilyVars.logic.fg,
  note: nodeFamilyVars.neutral.fg,
  response: nodeFamilyVars.output.fg,
  unknown: 'var(--muted-foreground)'
}
