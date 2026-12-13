import type { Node as FlowNode, Edge as FlowEdge } from "@xyflow/react";

// Build the backend-compatible export JSON for a canvas (pure — no DOM, testable).
export function buildWorkflowExportJson(nodes: FlowNode[], edges: FlowEdge[], name: string) {
  return {
    workflow: {
      metadata: {
        name,
        description: "",
        version: "1.0.0",
        tags: []
      },
      config: {
        enable_checkpointing: true,
        checkpointer_type: "postgres",
        stream_mode: "updates"
      },
      state_schema: {
        fields: {}
      },
      nodes: nodes.map(node => ({
        id: node.id,
        type: String(node.data.nodeType || node.type),
        name: String(node.data.label || ""),
        description: String(node.data.description || ""),
        x: Math.round(node.position.x),
        y: Math.round(node.position.y),
        ...(node.data.llm_config ? { llm_config: node.data.llm_config } : {}),
        ...(node.data.agent_config ? { agent_config: node.data.agent_config } : {}),
        ...(node.data.tool_config ? { tool_config: node.data.tool_config } : {}),
        ...(node.data.function_config ? { function_config: node.data.function_config } : {}),
        ...(node.data.transformer_config ? { transformer_config: node.data.transformer_config } : {}),
        ...(node.data.conditional_config ? { conditional_config: node.data.conditional_config } : {}),
        ...(node.data.if_else_config ? { if_else_config: node.data.if_else_config } : {}),
        ...(node.data.llm_router_config ? { llm_router_config: node.data.llm_router_config } : {}),
        ...(node.data.loop_config ? { loop_config: node.data.loop_config } : {}),
        ...(node.data.interrupt_config ? { interrupt_config: node.data.interrupt_config } : {}),
        ...(node.data.guardrails_config ? { guardrails_config: node.data.guardrails_config } : {}),
        ...(node.data.knowledge_config ? { knowledge_config: node.data.knowledge_config } : {}),
        ...(node.data.files_config ? { files_config: node.data.files_config } : {}),
      })),
      edges: edges.map(edge => ({
        source: edge.source,
        target: edge.target,
        condition: null
      })),
      entry_point: "__start__"
    },
    input: {},
    config: {
      thread_id: null
    },
    stream: true
  };
}

// Build the export JSON and trigger a browser download.
export function exportWorkflow(nodes: FlowNode[], edges: FlowEdge[], name: string): void {
  const workflowJSON = buildWorkflowExportJson(nodes, edges, name);

  const blob = new Blob([JSON.stringify(workflowJSON, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `${name.toLowerCase().replace(/\s+/g, '_')}_workflow.json`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}
