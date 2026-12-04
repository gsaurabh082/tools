import { spawn } from 'child_process';
import { LLMProvider, LLMMessage, ToolCallRecord } from './LLMProvider';

/** Read-only built-in Claude Code tools; no Bash/Edit/Write so the agent can't change anything. */
const READ_ONLY_TOOLS = 'Read,Grep,Glob';

export interface CliAgentResult {
  text: string;
  trace: ToolCallRecord[];
  iterations: number;
}

/**
 * Runs the locally installed Claude Code CLI headlessly (`claude -p`) with read-only tools,
 * using the user's existing Claude login – no API key needed.
 */
export class ClaudeCliProvider implements LLMProvider {
  readonly supportsTools = false;
  readonly nativeAgent = true;

  constructor(private model?: string, private command = process.env.CLAUDE_CLI_PATH ?? 'claude') {}

  async chat(systemPrompt: string, messages: LLMMessage[]): Promise<string> {
    const prompt = messages.map((m) => m.content).join('\n\n');
    return (await this.run(systemPrompt, prompt, process.cwd(), '', undefined, undefined)).text;
  }

  async runAgent(
    systemPrompt: string,
    prompt: string,
    cwd: string,
    onToolCall?: (r: ToolCallRecord) => void,
    signal?: AbortSignal,
    timeoutMs = 15 * 60_000,
    maxTurns?: number,
  ): Promise<CliAgentResult> {
    return this.run(systemPrompt, prompt, cwd, READ_ONLY_TOOLS, onToolCall, signal, timeoutMs, maxTurns);
  }

  private run(
    systemPrompt: string,
    prompt: string,
    cwd: string,
    tools: string,
    onToolCall?: (r: ToolCallRecord) => void,
    signal?: AbortSignal,
    timeoutMs = 15 * 60_000,
    maxTurns?: number,
  ): Promise<CliAgentResult> {
    const args = [
      '-p', '--output-format', 'stream-json', '--verbose',
      '--no-session-persistence',
      '--tools', tools,                       // '' disables all tools
      '--permission-mode', 'dontAsk',          // anything not allowed is denied, never prompts
    ];
    if (tools) args.push('--allowedTools', tools);
    if (this.model) args.push('--model', this.model);
    if (maxTurns) args.push('--max-turns', String(maxTurns));

    // The system prompt goes in with the task so the command line stays short on Windows.
    const stdin = `${systemPrompt}\n\n---\n\n${prompt}`;

    return new Promise((resolve, reject) => {
      // Drop API-key vars so the CLI uses the user's own login instead of a (possibly stale) key from .env.
      const env = { ...process.env };
      delete env.ANTHROPIC_API_KEY;
      delete env.ANTHROPIC_AUTH_TOKEN;
      const child = spawn(this.command, args, { cwd, env, shell: process.platform === 'win32', windowsHide: true });
      const trace: ToolCallRecord[] = [];
      let buf = '';
      let stderr = '';
      let finalText = '';
      let failure: string | undefined;
      let turns = 0;

      const timer = setTimeout(() => { failure = 'Claude CLI timed out'; child.kill(); }, timeoutMs);
      signal?.addEventListener('abort', () => { failure = 'Aborted'; child.kill(); });

      const handle = (line: string) => {
        if (!line.trim()) return;
        let ev: Record<string, any>;
        try { ev = JSON.parse(line); } catch { return; }
        if (ev.type === 'assistant') {
          turns++;
          for (const b of ev.message?.content ?? []) {
            if (b.type !== 'tool_use') continue;
            const rec: ToolCallRecord = {
              step: trace.length + 1, name: b.name, input: b.input ?? {}, resultPreview: '', isError: false,
            };
            trace.push(rec);
            onToolCall?.(rec);
          }
        } else if (ev.type === 'user') {
          // Attach a preview of the tool result to the matching call (best effort, in order).
          for (const b of ev.message?.content ?? []) {
            if (b.type !== 'tool_result') continue;
            const pending = trace.find((t) => !t.resultPreview);
            if (!pending) continue;
            const c = typeof b.content === 'string' ? b.content : JSON.stringify(b.content ?? '');
            pending.resultPreview = c.slice(0, 400);
            pending.isError = !!b.is_error;
          }
        } else if (ev.type === 'result') {
          if (ev.is_error) failure = String(ev.result ?? ev.subtype ?? 'Claude CLI error');
          else finalText = String(ev.result ?? '');
        }
      };

      child.stdout.on('data', (d: Buffer) => {
        buf += d.toString('utf-8');
        let i: number;
        while ((i = buf.indexOf('\n')) >= 0) { handle(buf.slice(0, i)); buf = buf.slice(i + 1); }
      });
      child.stderr.on('data', (d: Buffer) => { stderr += d.toString('utf-8'); });
      child.on('error', (e) => { clearTimeout(timer); reject(new Error(`Could not start Claude CLI (${this.command}): ${e.message}`)); });
      child.on('close', (code) => {
        clearTimeout(timer);
        handle(buf);
        if (failure) return reject(new Error(failure));
        if (code !== 0 && !finalText) return reject(new Error(`Claude CLI exited ${code}: ${stderr.slice(0, 500)}`));
        if (!finalText.trim()) return reject(new Error('Claude CLI returned no text'));
        resolve({ text: finalText.trim(), trace, iterations: turns });
      });

      child.stdin.write(stdin);
      child.stdin.end();
    });
  }
}
