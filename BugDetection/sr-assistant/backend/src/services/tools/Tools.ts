import * as fs from 'fs';
import * as path from 'path';
import { execFile } from 'child_process';
import { promisify } from 'util';
import { JiraClient } from '../jira/JiraClient';
import { Sandbox, SandboxError } from './Sandbox';

const execFileP = promisify(execFile);

export interface ToolDef {
  name: string;
  description: string;
  input_schema: { type: 'object'; properties: Record<string, unknown>; required?: string[] };
}

export interface ToolContext {
  sandbox: Sandbox;
  jira?: JiraClient;
}

const MAX_READ_LINES = 300;
const MAX_GREP_RESULTS = 60;
const MAX_LINE_LEN = 300;

export const TOOL_DEFS: ToolDef[] = [
  {
    name: 'list_repos',
    description: 'List the top-level repositories/projects in the workspace with a detected tech stack and Maven modules. Call first to decide which repos matter.',
    input_schema: { type: 'object', properties: {} },
  },
  {
    name: 'find_files',
    description: 'Find files by case-insensitive name substring (e.g. "StudyService", "V12", ".sql"). Optionally limit to a sub-path.',
    input_schema: {
      type: 'object',
      properties: {
        name: { type: 'string', description: 'Substring of the file name' },
        path: { type: 'string', description: 'Workspace-relative directory to search in (default: whole workspace)' },
      },
      required: ['name'],
    },
  },
  {
    name: 'grep',
    description: 'Regex search over text files (java, xml, sql, properties, yml, json, ts, md...). Returns file:line: text. Use specific patterns; narrow with path/ext.',
    input_schema: {
      type: 'object',
      properties: {
        pattern: { type: 'string', description: 'JavaScript regular expression' },
        path: { type: 'string', description: 'Workspace-relative directory or file (default: whole workspace)' },
        ext: { type: 'string', description: 'Only files with this extension, e.g. "java" or "sql"' },
        ignore_case: { type: 'boolean' },
      },
      required: ['pattern'],
    },
  },
  {
    name: 'read_file',
    description: `Read a file (or line range, max ${MAX_READ_LINES} lines per call) with line numbers. Cite findings as path:line.`,
    input_schema: {
      type: 'object',
      properties: {
        path: { type: 'string' },
        start_line: { type: 'number' },
        end_line: { type: 'number' },
      },
      required: ['path'],
    },
  },
  {
    name: 'find_usages',
    description: 'Find usages of a class/method/constant/table name (whole-word match) across code, SQL and config.',
    input_schema: {
      type: 'object',
      properties: {
        symbol: { type: 'string' },
        path: { type: 'string', description: 'Optional directory to limit the search' },
      },
      required: ['symbol'],
    },
  },
  {
    name: 'read_migrations',
    description: 'List Flyway-style migrations (V<version>__*.sql) sorted by version. With `table`, only those mentioning the table, and show the latest few.',
    input_schema: {
      type: 'object',
      properties: {
        table: { type: 'string', description: 'Table or column name to filter on (optional)' },
        path: { type: 'string', description: 'Optional directory to limit the search' },
      },
    },
  },
  {
    name: 'git_log',
    description: 'Recent commit history for a file or directory in the workspace (read-only) – useful to find when/why behaviour changed.',
    input_schema: {
      type: 'object',
      properties: { path: { type: 'string' }, count: { type: 'number' } },
      required: ['path'],
    },
  },
  {
    name: 'get_jira_issue',
    description: 'Fetch another Jira issue (summary, description, comments, links) – e.g. a linked or similar SR to learn how it was resolved.',
    input_schema: { type: 'object', properties: { key: { type: 'string' } }, required: ['key'] },
  },
  {
    name: 'search_jira',
    description: 'Read-only JQL search for similar past SRs/bugs and their resolutions, e.g. text ~ "duplicate study" AND resolution is not EMPTY.',
    input_schema: {
      type: 'object',
      properties: { jql: { type: 'string' }, max_results: { type: 'number' } },
      required: ['jql'],
    },
  },
];

type Input = Record<string, unknown>;

export async function executeTool(name: string, input: Input, ctx: ToolContext): Promise<string> {
  try {
    switch (name) {
      case 'list_repos':      return listRepos(ctx);
      case 'find_files':      return findFiles(ctx, str(input.name), optStr(input.path));
      case 'grep':            return grep(ctx, str(input.pattern), optStr(input.path), optStr(input.ext), !!input.ignore_case);
      case 'read_file':       return readFile(ctx, str(input.path), num(input.start_line), num(input.end_line));
      case 'find_usages':     return grep(ctx, `\\b${escapeRe(str(input.symbol))}\\b`, optStr(input.path), undefined, false);
      case 'read_migrations': return readMigrations(ctx, optStr(input.table), optStr(input.path));
      case 'git_log':         return await gitLog(ctx, str(input.path), num(input.count));
      case 'get_jira_issue':  return await getJiraIssue(ctx, str(input.key));
      case 'search_jira':     return await searchJira(ctx, str(input.jql), num(input.max_results));
      default:                return `ERROR: unknown tool "${name}"`;
    }
  } catch (e) {
    const msg = e instanceof SandboxError ? e.message : (e as Error).message;
    return `ERROR: ${msg}`;
  }
}

// ── implementations ──────────────────────────────────────────────────────────

function listRepos({ sandbox }: ToolContext): string {
  const out: string[] = [];
  for (const e of fs.readdirSync(sandbox.root, { withFileTypes: true })) {
    if (!e.isDirectory() || e.name.startsWith('.') || e.name === 'bkp') continue;
    const dir = path.join(sandbox.root, e.name);
    const stack: string[] = [];
    const has = (f: string) => fs.existsSync(path.join(dir, f));
    if (has('pom.xml')) stack.push('maven');
    if (has('build.gradle') || has('build.gradle.kts')) stack.push('gradle');
    if (has('package.json')) stack.push('node');
    if (has('Dockerfile')) stack.push('docker');
    if (has('.git')) stack.push('git');
    let modules = '';
    if (has('pom.xml')) {
      try {
        const m = [...fs.readFileSync(path.join(dir, 'pom.xml'), 'utf-8').matchAll(/<module>([^<]+)<\/module>/g)].map((x) => x[1].trim());
        if (m.length) modules = ` modules: ${m.slice(0, 40).join(', ')}`;
      } catch { /* ignore */ }
    }
    out.push(`- ${e.name} [${stack.join(', ') || 'unknown'}]${modules}`);
  }
  return out.join('\n') || '(workspace is empty)';
}

function findFiles(ctx: ToolContext, name: string, p?: string): string {
  const needle = name.toLowerCase();
  const start = ctx.sandbox.resolve(p ?? '.');
  const hits: string[] = [];
  ctx.sandbox.walk(start, (f) => {
    if (path.basename(f).toLowerCase().includes(needle)) hits.push(ctx.sandbox.rel(f));
    return hits.length < 80;
  });
  return hits.join('\n') || 'No matching files';
}

function grep(ctx: ToolContext, pattern: string, p?: string, ext?: string, ignoreCase = false): string {
  let re: RegExp;
  try {
    re = new RegExp(pattern, ignoreCase ? 'i' : '');
  } catch (e) {
    return `ERROR: invalid regex: ${(e as Error).message}`;
  }
  const start = ctx.sandbox.resolve(p ?? '.');
  const wantExt = ext ? `.${ext.replace(/^\./, '').toLowerCase()}` : undefined;
  const results: string[] = [];
  const scan = (file: string) => {
    if (wantExt && path.extname(file).toLowerCase() !== wantExt) return true;
    let content: string;
    try { content = fs.readFileSync(file, 'utf-8'); } catch { return true; }
    const lines = content.split(/\r?\n/);
    for (let i = 0; i < lines.length; i++) {
      if (re.test(lines[i])) {
        results.push(`${ctx.sandbox.rel(file)}:${i + 1}: ${lines[i].trim().slice(0, MAX_LINE_LEN)}`);
        if (results.length >= MAX_GREP_RESULTS) return false;
      }
    }
    return true;
  };
  if (fs.existsSync(start) && fs.statSync(start).isFile()) scan(start);
  else ctx.sandbox.walk(start, scan);
  if (!results.length) return 'No matches';
  const note = results.length >= MAX_GREP_RESULTS ? `\n(truncated at ${MAX_GREP_RESULTS} results – narrow the pattern/path)` : '';
  return results.join('\n') + note;
}

function readFile(ctx: ToolContext, p: string, start?: number, end?: number): string {
  const abs = ctx.sandbox.resolve(p);
  if (!fs.existsSync(abs) || !fs.statSync(abs).isFile()) return `ERROR: not a file: ${p}`;
  if (!ctx.sandbox.isReadableFile(abs)) return `ERROR: unreadable (binary, too large or sensitive): ${p}`;
  const lines = fs.readFileSync(abs, 'utf-8').split(/\r?\n/);
  const from = Math.max(1, start ?? 1);
  const to = Math.min(lines.length, end ?? from + MAX_READ_LINES - 1, from + MAX_READ_LINES - 1);
  const body = lines.slice(from - 1, to).map((l, i) => `${from + i}: ${l.slice(0, 500)}`).join('\n');
  return `${ctx.sandbox.rel(abs)} (lines ${from}-${to} of ${lines.length})\n${body}`;
}

/** Parse the numeric segments of a Flyway version so V2 < V10 < V10_1. */
export function flywayVersion(file: string): number[] {
  const m = /^V([\d._]+)__/i.exec(path.basename(file)) ?? /^V([\d._]+)/i.exec(path.basename(file));
  return m ? m[1].split(/[._]/).filter(Boolean).map(Number) : [];
}

export function compareVersions(a: number[], b: number[]): number {
  for (let i = 0; i < Math.max(a.length, b.length); i++) {
    const d = (a[i] ?? 0) - (b[i] ?? 0);
    if (d) return d;
  }
  return 0;
}

function readMigrations(ctx: ToolContext, table?: string, p?: string): string {
  const start = ctx.sandbox.resolve(p ?? '.');
  const files: string[] = [];
  ctx.sandbox.walk(start, (f) => {
    if (/^V\d.*\.sql$/i.test(path.basename(f))) files.push(f);
    return true;
  });
  files.sort((a, b) => compareVersions(flywayVersion(a), flywayVersion(b)));
  if (!table) {
    const tail = files.slice(-40).map((f) => ctx.sandbox.rel(f));
    return `${files.length} migrations found; latest ${tail.length}:\n${tail.join('\n')}`;
  }
  const re = new RegExp(escapeRe(table), 'i');
  const matching = files.filter((f) => re.test(fs.readFileSync(f, 'utf-8')));
  if (!matching.length) return `No migration mentions "${table}" (${files.length} scanned)`;
  const shown = matching.slice(-5).map((f) => {
    const txt = fs.readFileSync(f, 'utf-8');
    return `### ${ctx.sandbox.rel(f)}\n${txt.length > 3000 ? txt.slice(0, 3000) + '\n-- [truncated]' : txt}`;
  });
  return `${matching.length} migration(s) mention "${table}" (oldest→newest, showing newest ${shown.length}):\n` +
    matching.map((f) => `- ${ctx.sandbox.rel(f)}`).join('\n') + '\n\n' + shown.join('\n\n');
}

async function gitLog(ctx: ToolContext, p: string, count?: number): Promise<string> {
  const abs = ctx.sandbox.resolve(p);
  const cwd = fs.existsSync(abs) && fs.statSync(abs).isDirectory() ? abs : path.dirname(abs);
  const n = String(Math.min(Math.max(count ?? 10, 1), 30));
  const { stdout } = await execFileP(
    'git', ['log', `-n${n}`, '--date=short', '--pretty=format:%h %ad %an: %s', '--', abs],
    { cwd, timeout: 15_000, maxBuffer: 1_000_000 },
  );
  return stdout.trim() || 'No history (not a git repo or untracked path)';
}

async function getJiraIssue(ctx: ToolContext, key: string): Promise<string> {
  if (!ctx.jira) return 'ERROR: Jira is not configured';
  if (!/^[A-Z][A-Z0-9]+-\d+$/.test(key)) return 'ERROR: invalid issue key';
  const i = await ctx.jira.getIssue(key);
  const comments = i.comments.slice(0, 8).map((c) => `- ${c.author} (${c.created}): ${c.body.slice(0, 800)}`).join('\n');
  return [
    `${i.key}: ${i.summary}`,
    `Type: ${i.issueType} | Status: ${i.status} | Resolution: ${i.resolution ?? '-'} | Fix: ${i.fixVersions.join(', ') || '-'}`,
    `Components: ${i.components.join(', ') || '-'}`,
    `Description:\n${i.description.slice(0, 3000)}`,
    i.linkedIssues.length ? `Links:\n${i.linkedIssues.map((l) => `- ${l.linkType} ${l.key} ${l.summary} [${l.status}]`).join('\n')}` : '',
    comments ? `Comments (newest first):\n${comments}` : '',
  ].filter(Boolean).join('\n');
}

async function searchJira(ctx: ToolContext, jql: string, max?: number): Promise<string> {
  if (!ctx.jira) return 'ERROR: Jira is not configured';
  const rows = await ctx.jira.searchIssues(jql, max ?? 10);
  if (!rows.length) return 'No issues found';
  return rows.map((r) => `${r.key} [${r.status}/${r.resolution || '-'}] ${r.summary} (fix: ${r.fixVersions || '-'}; ${r.components || '-'})`).join('\n');
}

// ── helpers ──────────────────────────────────────────────────────────────────

function str(v: unknown): string {
  if (typeof v !== 'string' || !v) throw new Error('missing required string argument');
  return v;
}
const optStr = (v: unknown): string | undefined => (typeof v === 'string' && v ? v : undefined);
const num = (v: unknown): number | undefined => (typeof v === 'number' && Number.isFinite(v) ? v : undefined);
const escapeRe = (s: string): string => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
