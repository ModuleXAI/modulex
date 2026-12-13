import { Edge } from "@/components/ai-elements/edge";
import { UniversalNode } from "@/components/workflow/nodes/universal-node";
import { StartNode } from "@/components/workflow/nodes/start-node";
import { EndNode } from "@/components/workflow/nodes/end-node";
import { ContainerNode } from "@/components/workflow/nodes/container-node";
import { NoteNode } from "@/components/workflow/nodes/note-node";

export const nodeTypes = {
  llm: UniversalNode,
  agent: UniversalNode,
  tool: UniversalNode,
  function: UniversalNode,
  transformer: UniversalNode,
  if_else: UniversalNode,
  llm_router: UniversalNode,
  loop: ContainerNode,
  conditional: UniversalNode, // pre-split alias — still rendered, never created
  parallel: UniversalNode, // removed type — still rendered, never created
  interrupt: UniversalNode,
  guardrails: UniversalNode,
  knowledge: UniversalNode,
  files: UniversalNode,
  workflow: UniversalNode, // Keep for backward compatibility
  manual_trigger: UniversalNode,
  schedule_trigger: UniversalNode,
  webhook_trigger: UniversalNode,
  api_trigger: UniversalNode,
  evaluator: UniversalNode,
  wait: UniversalNode,
  memory: UniversalNode,
  response: UniversalNode,
  note: NoteNode,
  start: StartNode,
  end: EndNode,
};

// Edge type definition
export const edgeTypes = {
  default: Edge.Default,
  animated: Edge.Animated,
  temporary: Edge.Temporary,
};
