import type { Node as FlowNode, Edge as FlowEdge } from '@xyflow/react'
import type { ModelStatus } from '@/lib/types/models'

export interface WorkflowSchema {
  metadata: {
    name: string
    description?: string
    version?: string
    tags?: string[]
    author?: string
  }
  config?: {
    recursion_limit?: number
    enable_checkpointing?: boolean
    checkpointer_type?: string
    stream_mode?: string
    enable_subgraph_streaming?: boolean
  }
  state_schema: {
    fields: Record<string, any>
  }
  nodes: Array<{
    id: string
    type: string
    name?: string
    description?: string
    x?: number
    y?: number
    llm_config?: any
    agent_config?: any
    tool_config?: any
    function_config?: any
    transformer_config?: any
    /** @deprecated Pre-split routing config. Read-only. */
    conditional_config?: any
    if_else_config?: any
    llm_router_config?: any
    /** The LoopConfig itself — one level shallower than the pre-split nesting. */
    loop_config?: any
    interrupt_config?: any
    guardrails_config?: GuardrailsConfig
    knowledge_config?: KnowledgeConfig
    files_config?: FilesConfig
    sub_workflow_config?: Record<string, any>
    manual_trigger_config?: Record<string, any>
    schedule_trigger_config?: Record<string, any>
    webhook_trigger_config?: Record<string, any>
    api_trigger_config?: Record<string, any>
    evaluator_config?: Record<string, any>
    wait_config?: Record<string, any>
    memory_config?: Record<string, any>
    note_config?: Record<string, any>
    response_config?: Record<string, any>
    config?: Record<string, any>
    data?: Record<string, any>
  }>
  edges: Array<{
    source: string
    target: string | null
    condition?: any
    route_map?: Record<string, string>
    data?: Record<string, any>
  }>
  entry_point: string
}

// Guardrails Configuration Types

export type PIIType =
  | 'email'
  | 'phone'
  | 'credit_card'
  | 'ssn'
  | 'ip_address'
  | 'mac_address'
  | 'iban'
  | 'url'
  | 'date_of_birth'
  | 'passport'
  | 'drivers_license'
  | 'tax_id'
  | 'custom'

export interface JsonValidationConfig {
  enabled: boolean
  schema?: Record<string, any>
  strict_mode?: boolean
}

export interface RegexValidationConfig {
  enabled: boolean
  pattern?: string
  flags?: string // i, m, s
  match_mode?: 'full_match' | 'contains' | 'search'
  error_message?: string
}

export interface PIIDetectionConfig {
  enabled: boolean
  pii_types?: PIIType[]
  action?: 'block' | 'mask' | 'flag'
  language?: string
  mask_char?: string
  mask_preserve_length?: boolean
  custom_patterns?: Record<string, string>
}

export interface HallucinationCheckConfig {
  enabled: boolean
  knowledge_base_id?: string | null
  model?: string
  confidence_threshold?: number
  method?: 'self_check' | 'knowledge_base' | 'hybrid'
}

export interface GuardrailsConfig {
  source: string
  json_validation?: JsonValidationConfig
  regex_validation?: RegexValidationConfig
  pii_detection?: PIIDetectionConfig
  hallucination_check?: HallucinationCheckConfig
  on_failure: 'block' | 'warn' | 'transform' | 'route'
  failure_route?: string
  continue_on_partial_failure?: boolean
}

// Knowledge Node Configuration — native ModuleX knowledge bases only
export type KnowledgeProviderType = 'modulexdb'
export type KnowledgeOutputFormat = 'chunks' | 'context' | 'both'

export interface KnowledgeConfig {
  // Connection (the selected KB's credential)
  credential_id: string | null
  provider_type?: KnowledgeProviderType

  // Query
  query: string
  query_from_input?: boolean

  // Retrieval settings
  top_k?: number
  min_score?: number
  max_tokens?: number

  // Filtering
  document_ids?: string[]

  // Output
  output_format?: KnowledgeOutputFormat
  include_metadata?: boolean
  include_source?: boolean
}

// Files Node Configuration — one flat bag; which keys a given operation needs
// is served, not declared here (see FilesOperationDefinition).
export interface FilesConfig {
  operation: string | null
  /** A file id, or a `{{node.id}}` template resolved at run time. */
  file_id?: string | null
  file_name?: string | null
  content?: string | null
  /** Omitted/null writes to the organization root. */
  folder_id?: string | null
}

// Builder Details Types - from /api/workflows/builder/details endpoint

// Output Schema - describes the output structure of a node or action
export interface OutputSchema {
  type: string
  description?: string
  default_type?: string
  properties?: Record<string, any>
  nullable?: boolean
  items?: Record<string, any>
}

// Provider Model - individual model within a provider
export interface ProviderModel {
  id: string
  display_name: string
  description: string
  provider: string
  provider_id: string
  speed: number
  intelligence: number
  supports_vision: boolean
  max_input_tokens: number
  max_output_tokens: number
  data_freshness: string
  input_usd_per_1m_tokens?: number
  output_usd_per_1m_tokens?: number
  body_extra?: Record<string, any>
  headers_extra?: Record<string, any>
  is_embedding?: boolean  // True if this is an embedding model
  embedding_dimension?: number  // Dimension of embedding vectors
  status?: ModelStatus  // absent ⇒ healthy
  replacement_id?: string | null  // model id requests route to when not healthy
}

// Provider - groups models by provider (e.g., OpenAI, Anthropic)
export interface Provider {
  name: string
  display_name: string
  description: string
  logo: string
  models: ProviderModel[]
}

// Action Parameter - parameter definition for tool actions
export interface ActionParameter {
  type: string
  required?: boolean
  description?: string
  default?: any
  enum?: string[]
  nullable?: boolean
}

// Tool Action - individual action within a tool
export interface ToolAction {
  name: string
  display_name?: string
  description: string
  parameters: Record<string, ActionParameter>
  output_schema?: OutputSchema | Record<string, any>
}

// Tool Definition - integration tool with its actions
export interface ToolDefinition {
  name: string
  display_name: string
  description: string
  logo: string
  categories: string[]
  actions: ToolAction[]
}

// Node Type Base - common properties for all node types
export interface NodeTypeBase {
  label: string
  description: string
  default_schema: Record<string, any>
  output_schema?: OutputSchema | null
  field_specs?: Record<string, NodeFieldSpec>
  category?: string
  is_entry_point?: boolean
  connectable?: boolean
  executes?: boolean
  terminal?: boolean
  constraint_note?: string
  runtime_state_note?: string
  secrets_note?: string
  grants_callability?: boolean
  /** How a downstream node references this one's output, e.g. `{{nodeId.matched_target}}`. */
  reference_syntax?: string
  /**
   * Served for a type the backend still accepts but no longer offers. The
   * palette filters on it, so the legacy `conditional` entry disappears by
   * itself when the split backend deploys — no extra frontend release.
   */
  deprecated?: boolean
  replaced_by?: string[]
}

export interface NodeFieldSpec {
  input: 'text' | 'textarea' | 'select' | 'multi_select' | 'toggle' | 'key_value' | 'criteria_list' | 'workflow_picker' | 'timezone' | 'color' | 'llm' | string
  value_type: 'string' | 'integer' | 'number' | 'boolean' | 'object' | 'array' | 'any' | string
  required?: boolean
  default?: unknown
  min?: number
  max?: number
  max_length?: number
  options?: string[]
  templatable?: boolean
  requires?: string
  item_fields?: string[]
}

export interface NodeTypeOptionDefinition {
  value: string
  label: string
  description?: string
  required_fields?: string[]
  optional_fields?: string[]
}

export interface MetadataDrivenNodeType extends NodeTypeBase {
  providers?: Provider[]
  operations?: NodeTypeOptionDefinition[]
  scopes?: NodeTypeOptionDefinition[]
  schedule_types?: NodeTypeOptionDefinition[]
}

// Node Type with Providers (LLM)
export interface NodeTypeWithProviders extends NodeTypeBase {
  providers: Provider[]
}

// Node Type with Providers and Tools (Agent)
export interface NodeTypeWithProvidersAndTools extends NodeTypeBase {
  providers: Provider[]
  available_tools: ToolDefinition[]
}

// Node Type with Tools only (Tool)
export interface NodeTypeWithTools extends NodeTypeBase {
  available_tools: ToolDefinition[]
}

// Builder Detail Parameter - for function/transformer parameters
export interface BuilderDetailParameter {
  name: string
  type: 'string' | 'number' | 'boolean' | 'array' | 'object' | 'select' | 'any'
  required: boolean
  description: string
  default?: any
  options?: string[] // For type: "select"
}

export interface BuilderDetailExtraInfo {
  input_type: 'string' | 'array' | 'object' | 'number' | 'any' | 'date'
  output_type: 'string' | 'array' | 'object' | 'number' | 'any' | 'boolean'
}

// Builder Detail - function or transformer definition
// Note: Backend doesn't include id or node_type in the response, these are optional
export interface BuilderDetail {
  id?: string
  node_type?: 'function' | 'transformer'
  name: string
  display_name: string
  description: string
  category: string
  parameters: BuilderDetailParameter[]
  examples?: Record<string, any> | null
  extra_info?: BuilderDetailExtraInfo | null
}

// Node Type with Functions
export interface NodeTypeWithFunctions extends NodeTypeBase {
  functions: BuilderDetail[]
}

// Node Type with Operations (Transformer)
export interface NodeTypeWithOperations extends NodeTypeBase {
  operations: BuilderDetail[]
}

// Loop Configuration Types
export type LoopMode = 'for' | 'foreach' | 'while'

export interface LoopConfig {
  loop_id: string
  mode: LoopMode
  // FOR mode
  iterations?: number
  iterations_ref?: string | null
  // FOREACH mode
  collection?: string | null
  parallel?: boolean
  // WHILE mode
  condition?: string | null
  // Common settings
  max_iterations: number
  /** @deprecated Body membership is authored with root-level parent_id. */
  body_target?: string | null
  body_end?: string | null  // Last node in loop body (for multi-node loops). If null, body_target is used.
  exit_target?: string | null
  accumulate?: boolean
  accumulate_from?: string | null
}

export interface LoopCondition {
  type: 'loop'
  loop_config: LoopConfig
}

// Loop Mode Definition (from API node_types.conditional.condition_types.loop.loop_modes)
export interface LoopModeDefinition {
  value: LoopMode
  label: string
  description: string
  required_fields: string[]
  optional_fields?: string[]
}

// Condition Type Base — legacy builder-details shape, under the deprecated
// node_types.conditional entry. Deleted from the payload in backend PR-2.
export interface ConditionTypeBase {
  label: string
  description: string
  default_schema: Record<string, any>
}

export interface LoopConditionType extends ConditionTypeBase {
  default_schema: LoopCondition
  loop_modes: LoopModeDefinition[]
  state_fields_created: string[]
}

// Condition Types (under the deprecated node_types.conditional entry)
export interface ConditionTypes {
  expression?: ConditionTypeBase
  llm?: ConditionTypeBase
  loop?: LoopConditionType
}

// Files Node — the served operation catalog IS the field contract. Each entry
// mirrors the backend's own config validator, so the canvas renders exactly the
// fields the save-time validator enforces and can never drift from it.
export interface FilesOperationDefinition {
  value: string
  label: string
  description?: string
  required_fields: string[]
  optional_fields?: string[]
}

// The files node's output shape varies by the selected operation, so the served
// schema is a discriminated envelope rather than one OutputSchema.
export interface FilesOutputSchema {
  type: 'dynamic'
  by_operation: Record<string, OutputSchema | Record<string, any>>
}

export interface NodeTypeFiles extends Omit<NodeTypeBase, 'output_schema'> {
  operations: FilesOperationDefinition[]
  output_schema?: FilesOutputSchema | null
  reference_syntax?: string
}

// One entry of the served comparison-operator palette. `unary: true` marks the
// operators whose right-hand value input is hidden.
export interface ConditionOperatorDefinition {
  value: string
  label: string
  description?: string
  unary?: boolean
}

/**
 * @deprecated Pre-split routing node type. Kept because the backend keeps
 * serving it (flagged `deprecated`) for one deploy cycle, then deletes it.
 */
export interface NodeTypeConditional extends NodeTypeBase {
  condition_types?: ConditionTypes
  condition_operators?: ConditionOperatorDefinition[]
}

// `if_else` — the new home of the canonical operator list.
export interface NodeTypeIfElse extends NodeTypeBase {
  condition_operators?: ConditionOperatorDefinition[]
}

// `loop` — default_schema carries a FLAT loop_config (no conditional_config level).
export interface NodeTypeLoop extends NodeTypeBase {
  loop_modes?: LoopModeDefinition[]
  config_fields?: Record<string, any>
  state_fields_created?: string[]
}

// All Node Types in the response
export interface NodeTypes {
  llm: NodeTypeWithProviders
  agent: NodeTypeWithProvidersAndTools
  tool: NodeTypeWithTools
  interrupt: NodeTypeBase
  /** @deprecated Served with `deprecated: true` in PR-1, gone in PR-2. */
  conditional?: NodeTypeConditional
  // The three split routing types. Optional: a backend that predates the split
  // serves none of them, so every lookup has to degrade rather than throw.
  if_else?: NodeTypeIfElse
  llm_router?: NodeTypeBase
  loop?: NodeTypeLoop
  function: NodeTypeWithFunctions
  transformer: NodeTypeWithOperations
  guardrails: NodeTypeBase
  knowledge: NodeTypeBase
  // Optional: a backend that predates the files node serves no entry at all,
  // and the config panel degrades to an unavailable state rather than guessing.
  files?: NodeTypeFiles
  workflow?: MetadataDrivenNodeType
  manual_trigger?: MetadataDrivenNodeType
  schedule_trigger?: MetadataDrivenNodeType
  webhook_trigger?: MetadataDrivenNodeType
  api_trigger?: MetadataDrivenNodeType
  evaluator?: MetadataDrivenNodeType
  wait?: MetadataDrivenNodeType
  memory?: MetadataDrivenNodeType
  note?: MetadataDrivenNodeType
  response?: MetadataDrivenNodeType
}

// Main Builder Details Response
export interface BuilderDetailsResponse {
  node_types: NodeTypes
  features?: {
    /** Backend splices `{{...ref}}` list items in place (array spread). */
    array_spread?: boolean
  }
}
