// Main inspector components
export { InspectorShell, NodeInspectorPanel } from "./inspector-shell";
export type {
  InspectorShellProps,
  NodeInspectorCommonProps,
  NodeInspectorWithProvidersProps,
  NodeInspectorWithToolsProps,
  NodeInspectorWithRoutesProps,
  NodeInspectorWithGraphProps,
  CredentialsAccess,
} from "./inspector-shell";

export { InspectorHeader, NODE_TYPE_CONFIG } from "./inspector-header";
export type { InspectorHeaderProps } from "./inspector-header";

export { InspectorConnections } from "./inspector-connections";
export type { InspectorConnectionsProps } from "./inspector-connections";

export { InspectorEmpty } from "./inspector-empty";

// Section components
export { SectionWrapper } from "./sections/section-wrapper";
export type { SectionWrapperProps } from "./sections/section-wrapper";

// Shared components
export { TagsInput } from "./shared/tags-input";
export type { TagsInputProps } from "./shared/tags-input";

export { LLMConfigSection } from "./shared/llm-config-section";
export type { LLMConfigSectionProps, LLMConfig } from "./shared/llm-config-section";

// Node type inspectors
export { LLMInspector } from "./node-types/llm-inspector";
export { AgentInspector } from "./node-types/agent-inspector";
export { ToolInspector } from "./node-types/tool-inspector";
export { FunctionInspector } from "./node-types/function-inspector";
export { TransformerInspector } from "./node-types/transformer-inspector";
export { ConditionalInspector } from "./node-types/conditional-inspector";
export { IfElseInspector } from "./node-types/if-else-inspector";
export { LLMRouterInspector } from "./node-types/llm-router-inspector";
export { LoopInspector } from "./node-types/loop-inspector";
export { InterruptInspector } from "./node-types/interrupt-inspector";
export { KnowledgeInspector } from "./node-types/knowledge-inspector";
export { FilesInspector } from "./node-types/files-inspector";
export { GuardrailsInspector } from "./node-types/guardrails-inspector";
export { StartInspector } from "./node-types/start-inspector";
export { EndInspector } from "./node-types/end-inspector";
