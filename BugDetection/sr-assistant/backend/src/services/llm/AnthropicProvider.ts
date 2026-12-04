import Anthropic from '@anthropic-ai/sdk';
import {
  LLMProvider, LLMMessage, ToolSpec, ToolCallRecord, ToolLoopOptions, ToolLoopResult,
} from './LLMProvider';

const MAX_TOOL_RESULT_CHARS = 20_000;

export class AnthropicProvider implements LLMProvider {
  readonly supportsTools = true;
  private client: Anthropic;
  private model: string;

  constructor(apiKey: string, model: string) {
    this.client = new Anthropic({ apiKey, maxRetries: 3 });
    this.model = model;
  }

  async chat(systemPrompt: string, messages: LLMMessage[]): Promise<string> {
    const response = await this.client.messages.create({
      model: this.model,
      max_tokens: 8192,
      system: systemPrompt,
      messages: messages.map((m) => ({ role: m.role, content: m.content })),
    });
    return textOf(response.content);
  }

  /**
   * Agentic loop: the model may call read-only tools repeatedly until it produces a final answer
   * or the iteration budget is spent, at which point it is told to conclude with what it has.
   */
  async chatWithTools(
    systemPrompt: string,
    messages: LLMMessage[],
    tools: ToolSpec[],
    execute: (name: string, input: Record<string, unknown>) => Promise<string>,
    options: ToolLoopOptions = {},
  ): Promise<ToolLoopResult> {
    const maxIterations = options.maxIterations ?? 25;
    const convo: Anthropic.MessageParam[] = messages.map((m) => ({ role: m.role, content: m.content }));
    const trace: ToolCallRecord[] = [];
    let step = 0;

    for (let iter = 1; iter <= maxIterations; iter++) {
      const response = await this.client.messages.create(
        { model: this.model, max_tokens: 8192, system: systemPrompt, tools, messages: convo },
        { signal: options.signal },
      );
      convo.push({ role: 'assistant', content: response.content });

      if (response.stop_reason !== 'tool_use') {
        return { text: textOf(response.content), trace, iterations: iter, budgetExhausted: false };
      }

      const results: Anthropic.ToolResultBlockParam[] = [];
      for (const block of response.content) {
        if (block.type !== 'tool_use') continue;
        const input = (block.input ?? {}) as Record<string, unknown>;
        let output: string;
        try {
          output = await execute(block.name, input);
        } catch (e) {
          output = `ERROR: ${(e as Error).message}`;
        }
        const isError = output.startsWith('ERROR:');
        const clipped = output.length > MAX_TOOL_RESULT_CHARS
          ? output.slice(0, MAX_TOOL_RESULT_CHARS) + '\n[output truncated]'
          : output;
        const rec: ToolCallRecord = {
          step: ++step, name: block.name, input, resultPreview: clipped.slice(0, 400), isError,
        };
        trace.push(rec);
        options.onToolCall?.(rec);
        results.push({ type: 'tool_result', tool_use_id: block.id, content: clipped, is_error: isError });
      }
      convo.push({ role: 'user', content: results });
    }

    // Budget exhausted: force a final answer with no further tool use.
    convo.push({
      role: 'user',
      content: 'Investigation budget is exhausted. Produce the final report now using only the evidence gathered. '
        + 'Mark anything not verified as Inferred or Unknown.',
    });
    // Tool blocks are flattened to text so the request is valid without a `tools` definition.
    const final = await this.client.messages.create(
      { model: this.model, max_tokens: 8192, system: systemPrompt, messages: mergeSameRole(convo.map(stripToolBlocks)) },
      { signal: options.signal },
    );
    return { text: textOf(final.content), trace, iterations: maxIterations, budgetExhausted: true };
  }
}

function textOf(content: Anthropic.ContentBlock[]): string {
  const text = content.filter((b): b is Anthropic.TextBlock => b.type === 'text').map((b) => b.text).join('\n').trim();
  if (!text) throw new Error('Anthropic returned no text content');
  return text;
}

/** Flatten tool blocks into plain text (used for the final no-tools call). */
function stripToolBlocks(m: Anthropic.MessageParam): Anthropic.MessageParam {
  if (typeof m.content === 'string') return m;
  const parts = (m.content as Array<
    Anthropic.TextBlockParam | Anthropic.ToolUseBlockParam | Anthropic.ToolResultBlockParam | Anthropic.ImageBlockParam
  >).map((b) => {
    if (b.type === 'text') return b.text;
    if (b.type === 'tool_use') return `[tool call: ${b.name} ${JSON.stringify(b.input)}]`;
    if (b.type === 'tool_result') return `[tool result]\n${typeof b.content === 'string' ? b.content : ''}`;
    return '';
  });
  return { role: m.role, content: parts.filter(Boolean).join('\n') };
}

/** The API requires alternating roles; flattening can leave consecutive same-role messages. */
function mergeSameRole(msgs: Anthropic.MessageParam[]): Anthropic.MessageParam[] {
  const out: Anthropic.MessageParam[] = [];
  for (const m of msgs) {
    const last = out[out.length - 1];
    if (last && last.role === m.role && typeof last.content === 'string' && typeof m.content === 'string') {
      last.content = `${last.content}

${m.content}`;
    } else {
      out.push({ role: m.role, content: m.content });
    }
  }
  return out;
}
