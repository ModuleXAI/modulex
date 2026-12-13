type PromptFields = {
  user_prompt?: string | null;
  prompt_template?: string | null;
};

/** Read prompts with the same precedence as LLMNodeConfig and AgentNodeConfig. */
export function nodePrompt(config?: PromptFields | null): string {
  return config?.user_prompt || config?.prompt_template || "";
}

/** Keep a legacy field in sync so clearing the editor cannot bring an old value back. */
export function promptUpdate(config: PromptFields, value: string) {
  return config.prompt_template == null
    ? { user_prompt: value }
    : { user_prompt: value, prompt_template: value };
}
