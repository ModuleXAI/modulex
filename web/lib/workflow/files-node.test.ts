import { describe, test, expect } from "bun:test";
import {
  filesFieldPlan,
  filesOperationDef,
  filesOperations,
  filesOutputSchema,
  filesReferenceHints,
  filesStaleUrlPeers,
  filesTargetField,
  missingFilesFields,
} from "./files-node";

const OPERATIONS = [
  { value: "read", label: "Read", required_fields: ["file_id"], optional_fields: [] },
  { value: "get_content", label: "Get Content", required_fields: ["file_id"], optional_fields: [] },
  {
    value: "write",
    label: "Write",
    required_fields: ["file_name", "content"],
    optional_fields: ["folder_id"],
  },
  { value: "append", label: "Append", required_fields: ["file_id", "content"], optional_fields: [] },
];

const details = {
  node_types: {
    files: {
      label: "Files",
      description: "",
      default_schema: {},
      operations: OPERATIONS,
      output_schema: {
        type: "dynamic" as const,
        by_operation: {
          read: {
            type: "object",
            properties: {
              files: {
                type: "array",
                items: {
                  type: "object",
                  properties: {
                    id: { type: "string" },
                    name: { type: "string" },
                    url: { type: "string" },
                  },
                },
              },
            },
          },
          get_content: {
            type: "object",
            properties: { contents: { type: "array", items: { type: "string" } } },
          },
          write: {
            type: "object",
            properties: { id: { type: "string" }, url: { type: "string" } },
          },
        },
      },
    },
  },
} as any;

const filesNode = (id: string, config: Record<string, unknown>) =>
  ({ id, type: "files", position: { x: 0, y: 0 }, data: { nodeType: "files", files_config: config } }) as any;

describe("served operation catalog drives the fields", () => {
  test("field plan lists required fields before optional ones", () => {
    const plan = filesFieldPlan(filesOperationDef(details, "write"));
    expect(plan.fields).toEqual([
      { name: "file_name", required: true },
      { name: "content", required: true },
      { name: "folder_id", required: false },
    ]);
  });

  test("an operation the catalog does not serve yields no fields and no validation", () => {
    expect(filesOperationDef(details, "delete")).toBeNull();
    expect(filesFieldPlan(null).fields).toEqual([]);
    expect(missingFilesFields({ operation: "delete" }, null)).toEqual([]);
  });

  test("the target field is the one the operation itself declares", () => {
    expect(filesTargetField(filesOperationDef(details, "write"))).toBe("file_name");
    expect(filesTargetField(filesOperationDef(details, "append"))).toBe("file_id");
    expect(filesTargetField(filesOperationDef(details, "read"))).toBe("file_id");
    expect(filesTargetField(null)).toBeNull();
  });

  test("no catalog means no operations rather than a guessed default", () => {
    expect(filesOperations(null)).toEqual([]);
    expect(filesOperations({ node_types: {} } as any)).toEqual([]);
  });
});

describe("missingFilesFields", () => {
  test("a null file_id is the incomplete-config state", () => {
    expect(missingFilesFields({ operation: "read", file_id: null }, filesOperationDef(details, "read"))).toEqual([
      "file_id",
    ]);
  });

  test("an empty content is a legal value, an empty file_name is not", () => {
    const write = filesOperationDef(details, "write");
    expect(missingFilesFields({ operation: "write", file_name: "a.md", content: "" }, write)).toEqual([]);
    expect(missingFilesFields({ operation: "write", file_name: "   ", content: "x" }, write)).toEqual([
      "file_name",
    ]);
  });

  test("a template file_id counts as configured", () => {
    expect(
      missingFilesFields({ operation: "append", file_id: "{{writer.id}}", content: "x" }, filesOperationDef(details, "append"))
    ).toEqual([]);
  });
});

describe("reference hints follow the served per-operation schema", () => {
  test("read expands the array's item leaves", () => {
    expect(filesReferenceHints(details, "reader", "read")).toEqual([
      "{{reader.files[0].id}}",
      "{{reader.files[0].name}}",
      "{{reader.files[0].url}}",
    ]);
  });

  test("get_content yields the scalar element itself", () => {
    expect(filesReferenceHints(details, "grab", "get_content")).toEqual(["{{grab.contents[0]}}"]);
  });

  test("write yields flat properties", () => {
    expect(filesReferenceHints(details, "w", "write")).toEqual(["{{w.id}}", "{{w.url}}"]);
  });

  test("the dynamic envelope is unwrapped, never returned whole", () => {
    const schema = filesOutputSchema(details, "read");
    expect(schema?.type).toBe("object");
    expect(filesOutputSchema(details, "append")).toBeUndefined();
  });
});

describe("stale-url footgun detection", () => {
  test("an append and a read of the same literal file are peers", () => {
    const nodes = [
      filesNode("reader", { operation: "read", file_id: "f1" }),
      filesNode("appender", { operation: "append", file_id: "f1", content: "x" }),
    ];
    expect(filesStaleUrlPeers(nodes, "appender").map(n => n.id)).toEqual(["reader"]);
    expect(filesStaleUrlPeers(nodes, "reader").map(n => n.id)).toEqual(["appender"]);
  });

  test("an append referencing a write node resolves to that node's file", () => {
    const nodes = [
      filesNode("writer", { operation: "write", file_name: "a.md", content: "x" }),
      filesNode("appender", { operation: "append", file_id: "{{writer.id}}", content: "y" }),
    ];
    expect(filesStaleUrlPeers(nodes, "appender").map(n => n.id)).toEqual(["writer"]);
  });

  test("get_content is safe — it yields text, not a URL", () => {
    const nodes = [
      filesNode("grab", { operation: "get_content", file_id: "f1" }),
      filesNode("appender", { operation: "append", file_id: "f1", content: "x" }),
    ];
    expect(filesStaleUrlPeers(nodes, "appender")).toEqual([]);
  });

  test("different files are not peers", () => {
    const nodes = [
      filesNode("reader", { operation: "read", file_id: "f1" }),
      filesNode("appender", { operation: "append", file_id: "f2", content: "x" }),
    ];
    expect(filesStaleUrlPeers(nodes, "appender")).toEqual([]);
  });
});
