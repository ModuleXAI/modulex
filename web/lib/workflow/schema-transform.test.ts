// Modified for the self-hosted version of ModuleX.
import { describe, test, expect } from "bun:test";
import {
  extractNodeIdsFromExpression,
  transformWorkflowSchemaToReactFlow,
  transformJoinedEventToWorkflow,
  normalizeNodesAndEdges,
  projectFlowEdgesForSave,
} from "./schema-transform";

const wf = (schema: any) => ({ id: "w", workflow_schema: schema } as any);

describe("extractNodeIdsFromExpression", () => {
  test("returns ids that appear as quoted literals", () => {
    expect(extractNodeIdsFromExpression("state.get('a') and \"b\"", ["a", "b", "c"])).toEqual(["a", "b"]);
  });
  test("ignores ids not present as literals", () => {
    expect(extractNodeIdsFromExpression("nothing here", ["a"])).toEqual([]);
  });
});

describe("transformWorkflowSchemaToReactFlow", () => {
  test("returns empty for missing/invalid schema", () => {
    expect(transformWorkflowSchemaToReactFlow({ id: "w" } as any)).toEqual({ nodes: [], edges: [] });
    expect(transformWorkflowSchemaToReactFlow(wf({ nodes: undefined }))).toEqual({ nodes: [], edges: [] });
  });

  test("filters out the __start__ node and maps positions", () => {
    const { nodes } = transformWorkflowSchemaToReactFlow(
      wf({ nodes: [{ id: "__start__", type: "start", x: 0, y: 0 }, { id: "n1", type: "llm", x: 10, y: 20 }], edges: [] })
    );
    expect(nodes).toHaveLength(1);
    expect(nodes[0].id).toBe("n1");
    expect(nodes[0].position).toEqual({ x: 10, y: 20 });
  });

  test("hoists nested config (tool_config) onto node data", () => {
    const { nodes } = transformWorkflowSchemaToReactFlow(
      wf({ nodes: [{ id: "n1", type: "tool", x: 0, y: 0, config: { tool_config: { name: "search" } } }], edges: [] })
    );
    expect((nodes[0].data as any).tool_config).toEqual({ name: "search" });
  });

  test("read active prompts after a live edit to an imported node", () => {
    const current = { user_prompt: "Edited" };
    const imported = { user_prompt: "Imported" };
    const graph = {
      nodes: [
        { id: "chat", type: "llm", x: 0, y: 0, llm_config: imported, config: { llm_config: current } },
        { id: "review", type: "agent", x: 300, y: 0, config: { prompt_template: "Legacy" } },
        { id: "answer", type: "response", x: 600, y: 0, response_config: { body: "Result" } },
        { id: "child", type: "workflow", x: 900, y: 0, sub_workflow_config: { workflow_id: "child" } },
      ],
      edges: [],
    };
    const joined = transformJoinedEventToWorkflow({ workflowId: "sample", workflow: graph } as any);
    for (const source of [wf(graph), joined]) {
      const { nodes } = transformWorkflowSchemaToReactFlow(source);
      const data = (id: string) => nodes.find((node) => node.id === id)?.data;
      expect(data("chat")?.llm_config).toEqual(current);
      expect(data("review")?.agent_config).toEqual({ prompt_template: "Legacy" });
      expect(data("answer")?.response_config).toEqual({ body: "Result" });
      expect(data("child")?.sub_workflow_config).toEqual({ workflow_id: "child" });
    }
    expect(graph.nodes[0].llm_config).toBe(imported);
  });

  test("does not wrap a missing typed configuration as if it were a flat import", () => {
    const { nodes } = transformWorkflowSchemaToReactFlow(
      wf({ nodes: [
        { id: "chat", type: "llm", x: 0, y: 0, config: { llm_config: null } },
        { id: "review", type: "agent", x: 300, y: 0, config: { agent_config: {} }, agent_config: { user_prompt: "Old" } },
      ], edges: [] })
    );
    expect(nodes[0].data.llm_config).toBeUndefined();
    expect(nodes[1].data.agent_config).toEqual({});
  });

  test("hoists metadata-driven configs and restores graph capabilities", () => {
    const { nodes } = transformWorkflowSchemaToReactFlow(
      wf({
        nodes: [
          { id: "n", type: "note", x: 0, y: 0, config: { note_config: { text: "Keep this" } } },
          { id: "t", type: "manual_trigger", x: 0, y: 0, config: { manual_trigger_config: { enabled: true } } },
          { id: "r", type: "response", x: 0, y: 0, config: { response_config: { status_code: 200 } } },
        ],
        edges: [],
      })
    );

    expect((nodes.find((node) => node.id === "n")?.data as any).note_config).toEqual({ text: "Keep this" });
    expect((nodes.find((node) => node.id === "n")?.data as any).handles).toEqual({ target: false, source: false });
    expect((nodes.find((node) => node.id === "t")?.data as any).handles).toEqual({ target: false, source: true });
    expect((nodes.find((node) => node.id === "r")?.data as any).handles).toEqual({ target: true, source: false });
  });

  test("creates a default edge for a normal connection", () => {
    const { edges } = transformWorkflowSchemaToReactFlow(
      wf({ nodes: [{ id: "a", type: "llm", x: 0, y: 0 }, { id: "b", type: "llm", x: 100, y: 0 }], edges: [{ source: "a", target: "b" }] })
    );
    expect(edges).toHaveLength(1);
    expect(edges[0].type).toBe("default");
    expect((edges[0].data as any).isBackEdge).toBe(false);
  });

  test("marks a right-to-left edge as a back edge with smoothstep styling", () => {
    const { edges } = transformWorkflowSchemaToReactFlow(
      wf({ nodes: [{ id: "a", type: "llm", x: 100, y: 0 }, { id: "b", type: "llm", x: 0, y: 0 }], edges: [{ source: "a", target: "b" }] })
    );
    expect(edges[0].type).toBe("smoothstep");
    expect((edges[0].data as any).isBackEdge).toBe(true);
  });

  test("does not synthesize structural edges for a legacy loop condition", () => {
    const { edges } = transformWorkflowSchemaToReactFlow(
      wf({
        nodes: [{ id: "c", type: "conditional", x: 0, y: 0 }, { id: "body", type: "llm", x: 100, y: 0 }, { id: "out", type: "llm", x: 200, y: 0 }],
        edges: [{ source: "c", condition: { type: "loop", loop_config: { loop_id: "L", body_target: "body", exit_target: "out" } } }],
      })
    );
    expect(edges).toEqual([]);
  });

  test("hoists the split routing configs onto node data", () => {
    const { nodes } = transformWorkflowSchemaToReactFlow(
      wf({
        nodes: [
          { id: "r", type: "if_else", x: 0, y: 0, config: { if_else_config: { default_target: "z" } } },
          { id: "m", type: "llm_router", x: 0, y: 0, config: { llm_router_config: { routes: { a: "b" } } } },
          { id: "l", type: "loop", x: 0, y: 0, config: { loop_config: { loop_id: "L" } } },
        ],
        edges: [],
      })
    );
    expect((nodes.find((node) => node.id === "r")?.data as any).if_else_config).toEqual({ default_target: "z" });
    expect((nodes.find((node) => node.id === "m")?.data as any).llm_router_config).toEqual({ routes: { a: "b" } });
    expect((nodes.find((node) => node.id === "l")?.data as any).loop_config).toEqual({ loop_id: "L" });
  });

  test("does not synthesize structural edges from a loop node's stored config", () => {
    const { edges } = transformWorkflowSchemaToReactFlow(
      wf({
        nodes: [
          { id: "c", type: "loop", x: 0, y: 0, config: { loop_config: { loop_id: "L", body_target: "body", body_end: "body", exit_target: "out" } } },
          { id: "body", type: "llm", x: 100, y: 0 },
          { id: "out", type: "llm", x: 200, y: 0 },
        ],
        edges: [],
      })
    );
    expect(edges).toEqual([]);
  });

  test("keeps a legacy nested loop config readable without authoring arrows", () => {
    const { edges } = transformWorkflowSchemaToReactFlow(
      wf({
        nodes: [
          { id: "c", type: "conditional", x: 0, y: 0, config: { conditional_config: { condition_type: "loop", loop_config: { loop_id: "L", body_target: "body", exit_target: "out" } } } },
          { id: "body", type: "llm", x: 100, y: 0 },
          { id: "out", type: "llm", x: 200, y: 0 },
        ],
        edges: [],
      })
    );
    expect(edges).toEqual([]);
  });

  test("does not derive branch edges from an if_else node's config", () => {
    const { edges } = transformWorkflowSchemaToReactFlow(
      wf({
        nodes: [
          { id: "r", type: "if_else", x: 0, y: 0, config: { if_else_config: { routes: { condition_1: "a", default: "b" } } } },
          { id: "a", type: "llm", x: 100, y: 0 },
          { id: "b", type: "llm", x: 100, y: 100 },
        ],
        edges: [],
      })
    );
    expect(edges).toEqual([]);
  });

  test("does not derive route edges from an llm_router node's config", () => {
    const { edges } = transformWorkflowSchemaToReactFlow(
      wf({
        nodes: [
          { id: "r", type: "llm_router", x: 0, y: 0, config: { llm_router_config: { routes: { sales: "a", support: "b" } } } },
          { id: "a", type: "llm", x: 100, y: 0 },
          { id: "b", type: "llm", x: 100, y: 100 },
        ],
        edges: [],
      })
    );
    expect(edges).toEqual([]);
  });

  test("does not derive legacy conditional edges from config", () => {
    const { edges } = transformWorkflowSchemaToReactFlow(
      wf({
        nodes: [
          { id: "r", type: "conditional", x: 0, y: 0, config: { conditional_config: { condition_type: "expression", routes: { condition_1: "a" } } } },
          { id: "a", type: "llm", x: 100, y: 0 },
        ],
        edges: [],
      })
    );
    expect(edges).toEqual([]);
  });

  test("uses source_port verbatim without inferring from routing config", () => {
    const { edges } = transformWorkflowSchemaToReactFlow(
      wf({
        nodes: [
          { id: "r", type: "if_else", x: 0, y: 0, config: { if_else_config: { routes: { condition_1: "a" } } } },
          { id: "a", type: "llm", x: 100, y: 0 },
        ],
        edges: [{ source: "r", target: "a", source_port: "out" }],
      })
    );
    expect(edges).toHaveLength(1);
    expect(edges[0].sourceHandle).toBe("out");
  });

  test("maps every backend source_port to sourceHandle", () => {
    const { edges } = transformWorkflowSchemaToReactFlow(
      wf({
        nodes: [
          { id: "l", type: "loop", x: 0, y: 0, config: { loop_config: { loop_id: "L", routes: { condition_1: "a" } } } },
          { id: "a", type: "llm", x: 100, y: 0 },
          { id: "b", type: "llm", x: 100, y: 100 },
        ],
        edges: [
          { source: "l", target: "a", source_port: "body" },
          { source: "l", target: "b", source_port: "exit" },
        ],
      })
    );
    expect(edges.map((edge) => edge.sourceHandle)).toEqual(["body", "exit"]);
  });

  test("maps native nesting with relative positions and sorts the parent first", () => {
    const { nodes } = transformWorkflowSchemaToReactFlow(
      wf({
        nodes: [
          { id: "child", type: "llm", x: 25, y: 75, parent_id: "loop" },
          { id: "loop", type: "loop", x: 100, y: 200 },
        ],
        edges: [],
      }),
    );

    expect(nodes.map((node) => node.id)).toEqual(["loop", "child"]);
    expect(nodes[0].style).toMatchObject({ width: 400, height: 225 });
    expect(nodes[1]).toMatchObject({
      parentId: "loop",
      extent: "parent",
      position: { x: 25, y: 75 },
    });
  });

  // The input Handle declares id="in". An edge that leaves targetHandle null
  // never resolves to it, and ReactFlow falls back to a position that only
  // happens to look right while the node is horizontal.
  test("anchors every loaded edge to the named input handle", () => {
    const { edges } = transformWorkflowSchemaToReactFlow(
      wf({
        nodes: [
          { id: "a", type: "llm", x: 0, y: 0 },
          { id: "b", type: "llm", x: 300, y: 0 },
        ],
        edges: [{ source: "a", target: "b", source_port: "out" }],
      }),
    );

    expect(edges).toHaveLength(1);
    expect(edges[0].targetHandle).toBe("in");
    expect(edges[0].sourceHandle).toBe("out");
  });

  test("gives a downward vertical edge the same curve as a rightward horizontal one", () => {
    const { edges } = transformWorkflowSchemaToReactFlow(
      wf({
        nodes: [
          { id: "a", type: "llm", x: 200, y: 0, port_orientation: "vertical" },
          { id: "b", type: "llm", x: 188, y: 300, port_orientation: "vertical" },
          { id: "c", type: "llm", x: 188, y: 600, port_orientation: "vertical" },
        ],
        edges: [
          { source: "a", target: "b", source_port: "out" },
          { source: "c", target: "a", source_port: "out" },
        ],
      }),
    );

    const forward = edges.find((edge) => edge.source === "a")!;
    const loopBack = edges.find((edge) => edge.source === "c")!;

    expect(forward.type).toBe("default");
    expect(forward.data?.isBackEdge).toBe(false);
    expect(loopBack.type).toBe("smoothstep");
    expect(loopBack.data?.isBackEdge).toBe(true);
  });

  test("sizes a container from its members when no layout response has arrived", () => {
    const { nodes } = transformWorkflowSchemaToReactFlow(
      wf({
        nodes: [
          { id: "loop", type: "loop", x: 0, y: 0 },
          { id: "a", type: "llm", x: 90, y: 50, parent_id: "loop" },
          { id: "b", type: "llm", x: 90, y: 230, parent_id: "loop" },
          { id: "c", type: "llm", x: 90, y: 410, parent_id: "loop" },
        ],
        edges: [],
      }),
    );

    expect(nodes[0].style).toMatchObject({ width: 400, height: 560 });
  });

  test("prefers a served container size over the derived one", () => {
    const { nodes } = transformWorkflowSchemaToReactFlow(
      wf({
        nodes: [
          { id: "loop", type: "loop", x: 0, y: 0 },
          { id: "a", type: "llm", x: 90, y: 410, parent_id: "loop" },
        ],
        edges: [],
      }),
      { loop: { width: 860, height: 300 } },
    );

    expect(nodes[0].style).toMatchObject({ width: 860, height: 300 });
  });

  test("defaults unknown orientations and hoists any _config key", () => {
    const { nodes } = transformWorkflowSchemaToReactFlow(
      wf({
        nodes: [
          {
            id: "loop",
            type: "loop",
            x: 0,
            y: 0,
            port_orientation: "diagonal",
            config: { loop_config: { mode: "foreach", parallel: true } },
          },
        ],
        edges: [],
      }),
    );

    expect(nodes[0].data).toMatchObject({
      port_orientation: "horizontal",
      loop_config: { mode: "foreach", parallel: true },
    });
  });

  // `parallel` was removed as an authorable type, but stored workflows still
  // contain one and the backend keeps projecting it. It must survive the
  // transform as an ordinary node rather than vanish or be treated as a box.
  test("still renders a stored parallel node, without sizing it as a container", () => {
    const { nodes } = transformWorkflowSchemaToReactFlow(
      wf({
        nodes: [
          {
            id: "parallel",
            type: "parallel",
            name: "Old parallel",
            x: 0,
            y: 0,
            config: { parallel_config: { mode: "branches" } },
          },
          { id: "a", type: "llm", x: 90, y: 50, parent_id: "parallel" },
        ],
        edges: [],
      }),
    );

    const stored = nodes.find((node) => node.id === "parallel");
    expect(stored).toBeDefined();
    expect(stored!.type).toBe("parallel");
    expect(stored!.style).toBeUndefined();
    expect(stored!.data).toMatchObject({
      label: "Old parallel",
      parallel_config: { mode: "branches" },
    });
    expect(nodes.find((node) => node.id === "a")).toMatchObject({ parentId: "parallel" });
  });
});

describe("transformJoinedEventToWorkflow", () => {
  const joined = (over: any = {}) => ({
    workflowId: "w1",
    workflow: {
      metadata: { name: "Demo" },
      nodes: [{ id: "a", type: "llm" }, { id: "b", type: "llm" }],
      edges: [{ source: "a", target: "b" }],
      ...over,
    },
  } as any);

  test("computes entry_point as the node with no incoming edges", () => {
    const w = transformJoinedEventToWorkflow(joined());
    expect(w.workflow_schema!.entry_point).toBe("a");
  });

  test("defaults the name when metadata.name is absent", () => {
    const w = transformJoinedEventToWorkflow(joined({ metadata: {} }));
    expect(w.name).toBe("Untitled Workflow");
  });

  test("passes start_position through only when present", () => {
    const withPos = transformJoinedEventToWorkflow(joined({ start_position: { x: -200, y: 5 } }));
    expect((withPos.workflow_schema as any).start_position).toEqual({ x: -200, y: 5 });
    const without = transformJoinedEventToWorkflow(joined());
    expect("start_position" in (without.workflow_schema as any)).toBe(false);
  });
});

describe("normalizeNodesAndEdges", () => {
  test("drops __start__ and rounds node positions", () => {
    const out = normalizeNodesAndEdges(
      [{ id: "__start__", type: "start", position: { x: 1.4, y: 2.6 }, data: {} }, { id: "n1", type: "llm", position: { x: 10.6, y: 20.2 }, data: { k: 1 } }] as any,
      [{ id: "e1", source: "a", target: "b", data: {} }] as any
    );
    expect(out.nodes).toHaveLength(1);
    expect(out.nodes[0].position).toEqual({ x: 11, y: 20 });
    expect(out.edges[0]).toEqual({ id: "e1", source: "a", target: "b", data: {} });
  });
});

describe("projectFlowEdgesForSave", () => {
  test("persists source_port verbatim and excludes container-authored arrows", () => {
    const edges = projectFlowEdgesForSave(
      [
        { id: "branch", source: "if", sourceHandle: "branch-0", target: "a" },
        { id: "legacy", source: "old", sourceHandle: "out", target: "b" },
        { id: "structural", source: "loop", sourceHandle: "body", target: "inside" },
      ] as any,
      new Set(["loop"]),
    );

    expect(edges).toEqual([
      { source: "if", target: "a", source_port: "branch-0" },
      { source: "old", target: "b", source_port: "out" },
    ]);
  });
});
