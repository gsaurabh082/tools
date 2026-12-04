import * as path from 'path';
import { v4 as uuidv4 } from 'uuid';
import {
  AnalyzeResponse, AppSettings, JiraIssue, SRInput,
} from '../../types';
import { createLLMProvider } from '../llm/LLMFactory';
import { ClaudeCliProvider } from '../llm/ClaudeCliProvider';
import { ToolCallRecord } from '../llm/LLMProvider';
import { JiraClient } from '../jira/JiraClient';
import { Sandbox, SandboxError } from '../tools/Sandbox';
import { TOOL_DEFS, executeTool } from '../tools/Tools';
import { appFrames, parseExceptions, parseStackTrace } from '../tools/StackTrace';
import { buildSystemPrompt, buildUserMessage } from './PromptBuilder';
import { parseReport } from './ReportParser';
import { citationWarning, validateCitations } from './Citations';
import { saveAnalysis } from './AnalysisStore';

export type ProgressEvent =
  | { type: 'status'; message: string }
  | { type: 'tool'; call: ToolCallRecord };

export interface AnalyzeOptions {
  onProgress?: (e: ProgressEvent) => void;
  signal?: AbortSignal;
  maxIterations?: number;
  /** Fast triage for live incidents: ~10 tool calls, short answer. */
  quick?: boolean;
  /** Ticket text was imported from an XML export: do not contact Jira. */
  skipJira?: boolean;
}

/** Set once Anthropic rejects the configured key, so later requests go straight to the Claude CLI. */
let anthropicRejected = false;

const withCli = (s: AppSettings): AppSettings => ({ ...s, llm: { ...s.llm, type: 'claude-cli' } });
/** Key rejected, or the Anthropic API simply unreachable (corporate network/proxy): either way try the CLI. */
const isAuthError = (e: unknown): boolean => {
  const err = e as { status?: number; message?: string };
  return err.status === 401 || err.status === 403
    || /authentication_error|invalid x-api-key|invalid api key|connection error|ECONNREFUSED|ECONNRESET|ENOTFOUND|ETIMEDOUT|fetch failed|timed out/i.test(err.message ?? '');
};

/**
 * End-to-end SR analysis. If the Anthropic API key is missing or rejected, transparently falls back
 * to the locally installed, logged-in Claude CLI so an analysis never fails just because of the key.
 */
export async function analyzeSR(
  sr: SRInput,
  settings: AppSettings,
  opts: AnalyzeOptions = {},
): Promise<AnalyzeResponse> {
  const preferCli = settings.llm.type === 'anthropic' && (!settings.llm.anthropic?.apiKey || anthropicRejected);
  const first = preferCli ? withCli(settings) : settings;
  try {
    return await runAnalysis(sr, first, opts);
  } catch (e) {
    if (first.llm.type === 'anthropic' && isAuthError(e)) {
      anthropicRejected = true;
      opts.onProgress?.({ type: 'status', message: 'Anthropic API unavailable (key rejected or unreachable) – switching to the Claude CLI login…' });
      return runAnalysis(sr, withCli(settings), opts);
    }
    if (first.llm.type === 'claude-cli' && /authenticate|login|oauth|invalid api key/i.test((e as Error).message)) {
      throw Object.assign(
        new Error(`Claude CLI is not logged in for this backend process (${(e as Error).message}). Run "claude /login" in the same terminal that starts the backend, or set a valid ANTHROPIC_API_KEY.`),
        { status: 502 },
      );
    }
    throw e;
  }
}

/** One analysis attempt with the given settings: Jira → stack-trace seeding → agentic investigation → cited report. */
async function runAnalysis(
  sr: SRInput,
  settings: AppSettings,
  opts: AnalyzeOptions = {},
): Promise<AnalyzeResponse> {
  const started = Date.now();
  const progress = opts.onProgress ?? (() => undefined);

  // 1. Jira (read-only). A failure degrades gracefully when the caller supplied enough text.
  let jira: JiraClient | undefined;
  let jiraIssue: JiraIssue | undefined;
  if (settings.jira.baseUrl && !opts.skipJira) jira = new JiraClient(settings.jira);
  if (sr.jiraKey && jira) {
    progress({ type: 'status', message: `Fetching ${sr.jiraKey} from Jira…` });
    try {
      jiraIssue = await jira.getIssue(sr.jiraKey);
    } catch (e) {
      progress({ type: 'status', message: `Jira fetch failed: ${(e as Error).message}` });
      if (!sr.title && !sr.description) {
        throw Object.assign(new Error(`Could not fetch ${sr.jiraKey} from Jira and no SR text was supplied: ${(e as Error).message}`), { status: 502 });
      }
    }
  }
  if (!jiraIssue && !sr.title && !sr.description && !sr.logsOrStackTrace) {
    throw Object.assign(new Error('Provide a Jira key (with Jira configured) or SR text/logs'), { status: 400 });
  }

  const llm = createLLMProvider(settings.llm);
  const model = settings.llm.type === 'ollama' ? settings.llm.ollama?.model ?? ''
    : settings.llm.type === 'claude-cli' ? settings.llm.claudeCli?.model ?? 'claude-cli (default)'
    : settings.llm.anthropic?.model ?? '';

  let sandbox: Sandbox | undefined;
  try {
    sandbox = new Sandbox(settings.workspacePath);
  } catch (e) {
    if (!(e instanceof SandboxError)) throw e;
    progress({ type: 'status', message: `${e.message} – continuing without code access` });
  }

  const cli = llm instanceof ClaudeCliProvider && !!sandbox ? llm : undefined;
  const agentic = !!((llm.supportsTools && llm.chatWithTools && sandbox) || cli);
  const system = buildSystemPrompt();
  let user = buildUserMessage(sr, jiraIssue, agentic ? undefined : settings.workspacePath || undefined);

  if (agentic && sandbox) {
    const toolNote = cli
      ? 'Use the Read, Grep and Glob tools (working directory is the workspace root, so paths are relative to it). Jira data is already included above.'
      : 'You have read-only tools over the workspace and Jira.';
    user += '\n\n' + stackTraceSeed(sr, jiraIssue, sandbox);
    user += `\n\n## Investigation Instructions\n${toolNote} The workspace (\`${path.basename(sandbox.root)}\`) holds all repos. `
      + 'Where the system prompt names tools like list_repos/find_usages/read_migrations/git_log, use the tools you actually have instead. '
      + 'List the top-level folders first, locate code relevant to the SR (stack-trace classes first), read the real code, check migrations, and look at linked/similar SRs where available. '
      + 'Every claim about code must cite `path:line` from files you actually read; label claims Verified / Inferred / Unknown.';
    if (opts.quick) {
      user += '\n\n## QUICK TRIAGE MODE (live production issue)\n'
        + 'Be fast: use at most 10 tool calls, go straight to the most likely code, no broad exploration. '
        + 'Do NOT write sections A–M. Reply ONLY in this format, under 300 words:\n'
        + '### A. Short Summary\n(1–2 lines: what is going wrong)\n'
        + '### G. Root Cause Analysis\n(most likely cause with `path:line` evidence, tagged Verified/Inferred; list 1–2 alternatives)\n'
        + '### I. Recommended Fix\n(smallest safe change or workaround; prefer a hotfix-safe option)\n'
        + '### K. Test Plan\n(2–3 bullets to confirm the fix)\n'
        + '### L. Open Questions / Unverified Items\n(what to check next in logs/DB)';
    }
  }

  progress({ type: 'status', message: agentic ? 'Investigating codebase…' : 'Analyzing (non-agentic provider)…' });

  let rawMarkdown: string;
  let trace: ToolCallRecord[] = [];
  let iterations = 1;
  let budgetExhausted = false;

  if (cli && sandbox) {
    const r = await cli.runAgent(system, user, sandbox.root, (call) => progress({ type: 'tool', call }), opts.signal, opts.quick ? 4 * 60_000 : undefined, opts.quick ? 20 : undefined);
    rawMarkdown = r.text;
    trace = r.trace;
    iterations = r.iterations;
  } else if (agentic && sandbox) {
    const ctx = { sandbox, jira };
    const result = await llm.chatWithTools!(
      system,
      [{ role: 'user', content: user }],
      TOOL_DEFS,
      (name, input) => executeTool(name, input, ctx),
      {
        maxIterations: opts.maxIterations ?? (opts.quick ? 10 : 25),
        signal: opts.signal,
        onToolCall: (call) => progress({ type: 'tool', call }),
      },
    );
    rawMarkdown = result.text;
    trace = result.trace;
    iterations = result.iterations;
    budgetExhausted = result.budgetExhausted;
  } else {
    rawMarkdown = await llm.chat(system, [{ role: 'user', content: user }]);
  }

  const citations = sandbox ? validateCitations(rawMarkdown, sandbox) : { total: 0, verified: 0, invalid: [] };
  rawMarkdown += citationWarning(citations);

  const response: AnalyzeResponse = {
    analysisId: uuidv4(),
    timestamp: new Date().toISOString(),
    jiraKey: sr.jiraKey ?? jiraIssue?.key,
    report: parseReport(rawMarkdown),
    rawMarkdown,
    trace,
    citations,
    meta: { model, agentic, iterations, budgetExhausted, durationMs: Date.now() - started },
  };

  try {
    saveAnalysis(response);
  } catch (e) {
    console.warn('[Analyze] Could not persist analysis:', (e as Error).message);
  }
  return response;
}

/** Pre-parse stack traces from every text source and tell the agent exactly which files to open first. */
function stackTraceSeed(sr: SRInput, issue: JiraIssue | undefined, sandbox: Sandbox): string {
  const text = [
    sr.logsOrStackTrace, sr.description, issue?.description,
    ...(issue?.comments ?? []).map((c) => c.body),
  ].filter(Boolean).join('\n');
  const frames = appFrames(parseStackTrace(text)).slice(0, 15);
  const exceptions = parseExceptions(text);
  if (!frames.length && !exceptions.length) return '';

  const wanted = new Set(frames.map((f) => f.simpleClass));
  const located = new Map<string, string[]>();
  if (wanted.size) {
    sandbox.walk(sandbox.root, (f) => {
      const base = path.basename(f);
      if (base.endsWith('.java') && wanted.has(base.slice(0, -5))) {
        const k = base.slice(0, -5);
        located.set(k, [...(located.get(k) ?? []), sandbox.rel(f)]);
      }
      return true;
    });
  }

  const lines = ['## Pre-parsed Stack Trace (from SR text/comments/logs)'];
  if (exceptions.length) {
    lines.push('Exceptions:', ...exceptions.map((e) => `- ${e.type}${e.message ? `: ${e.message}` : ''}`));
  }
  if (frames.length) {
    lines.push('Application frames (top first) → workspace file:');
    for (const f of frames) {
      const files = located.get(f.simpleClass);
      lines.push(`- ${f.className}.${f.method}() line ${f.line} → ${files?.join(' | ') ?? '(source not found in workspace)'}`);
    }
  }
  return lines.join('\n');
}
