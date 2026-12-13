import { describe, expect, test } from "bun:test";
import { nodePrompt, promptUpdate } from "./node-prompt";

describe("LLM and Agent prompts", () => {
  test("prefer the current prompt in a graph with both fields", () => {
    expect(nodePrompt({ user_prompt: "Current {{record.title}}", prompt_template: "Old" })).toBe("Current {{record.title}}");
  });

  test("show legacy text when the current field is unset", () => {
    expect(nodePrompt({ prompt_template: "Old" })).toBe("Old");
    expect(nodePrompt({ user_prompt: null, prompt_template: "Old" })).toBe("Old");
    expect(nodePrompt({ user_prompt: "", prompt_template: "Old" })).toBe("Old");
    expect(nodePrompt()).toBe("");
  });

  test("write only the current field on new nodes", () => {
    expect(promptUpdate({}, "Read {{input}}")).toEqual({ user_prompt: "Read {{input}}" });
  });

  test("update and clear imported prompts without reviving stale text", () => {
    const imported = { prompt_template: "Imported" };
    const edited = { ...imported, ...promptUpdate(imported, "Edited") };
    expect(edited).toEqual({ user_prompt: "Edited", prompt_template: "Edited" });
    expect(nodePrompt({ ...edited, ...promptUpdate(edited, "") })).toBe("");
    expect(imported.prompt_template).toBe("Imported");
  });
});
