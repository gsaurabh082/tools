export interface LLMMessage {
  role: 'user' | 'assistant';
  content: string;
}

export interface ToolSpec {
  name: string;
  description: string;
  input_schema: { type: 'object'; properties: Record<string, unknown>; required?: string[] };
}

export interface ToolCallRecord {
  step: number;
  name: string;
  input: Record<string, unknown>;
  /** First part of the tool output (kept for the audit trace). */
  resultPreview: string;
  isError: boolean;
}

export interface ToolLoopOptions {
  maxIterations?: number;
  /** Called after every tool execution (progress streaming / trace). */
  onToolCall?: (rec: ToolCallRecord) => void;
  signal?: AbortSignal;
}

export interface ToolLoopResult {
  text: string;
  trace: ToolCallRecord[];
  iterations: number;
  /** True when the iteration budget was exhausted and the model was forced to conclude. */
  budgetExhausted: boolean;
}

export interface LLMProvider {
  /** True when the provider can drive an agentic tool loop. */
  readonly supportsTools: boolean;
  chat(systemPrompt: string, messages: LLMMessage[]): Promise<string>;
  chatWithTools?(
    systemPrompt: string,
    messages: LLMMessage[],
    tools: ToolSpec[],
    execute: (name: string, input: Record<string, unknown>) => Promise<string>,
    options?: ToolLoopOptions,
  ): Promise<ToolLoopResult>;
}
