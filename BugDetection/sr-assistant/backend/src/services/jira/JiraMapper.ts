import { JiraIssue, SRInput } from '../../types';

type Field = 'customerImpact' | 'stepsToReproduce' | 'expectedBehavior' | 'actualBehavior' | 'logsOrStackTrace';

const FIELD_PATTERNS: Array<[Field, RegExp]> = [
  ['stepsToReproduce',  /steps?\s*(to)?\s*reproduce|repro(duction)?\s*steps?|how to reproduce/i],
  ['expectedBehavior',  /expected\s*(behaviou?r|result|outcome)?|should\s+(be|happen)/i],
  ['actualBehavior',    /actual\s*(behaviou?r|result|outcome)?|observed|current\s*behaviou?r/i],
  ['customerImpact',    /(customer|clinical|business|user)?\s*impact|severity\s*justification|affected\s*(users|customers)/i],
  ['logsOrStackTrace',  /stack\s*trace|exception|log(s|\s*excerpt)?|error\s*message/i],
];

/** Split a line into [heading, inline text] when it looks like a heading ("h3. X", "*X:* text", "## X", "X: text"). */
function splitHeading(line: string): { heading: string; inline: string; marked: boolean } | undefined {
  const trimmed = line.trim();
  if (!trimmed || trimmed.length > 160) return undefined;
  const marked = /^(h[1-6]\.|#{1,6}\s|\*|_)/.test(trimmed);
  const stripped = trimmed.replace(/^(h[1-6]\.|#{1,6})\s*/, '').replace(/^[*_]+/, '');
  const colon = stripped.indexOf(':');
  let heading: string;
  let inline = '';
  if (colon >= 0 && colon <= 45) {
    heading = stripped.slice(0, colon);
    inline = stripped.slice(colon + 1).replace(/^[*_\s]+/, '');
  } else if (marked && stripped.length <= 45) {
    heading = stripped;
  } else {
    return undefined;
  }
  heading = heading.replace(/[*_]+$/g, '').trim();
  return /^[A-Za-z][A-Za-z /&-]*$/.test(heading) ? { heading, inline, marked } : undefined;
}

/** Split a free-text description into labelled sections when it uses recognisable headings. */
export function parseDescriptionSections(text: string): Partial<Record<Field, string>> {
  const out: Partial<Record<Field, string>> = {};
  if (!text) return out;
  let current: Field | undefined;
  const buf: string[] = [];
  const flush = () => {
    if (current && buf.length) {
      const body = buf.join('\n').trim();
      if (body) out[current] = out[current] ? `${out[current]}\n${body}` : body;
    }
    buf.length = 0;
  };

  for (const line of text.split(/\r?\n/)) {
    const h = splitHeading(line);
    const match = h ? FIELD_PATTERNS.find(([, re]) => re.test(h.heading)) : undefined;
    if (h && match) {
      flush();
      current = match[0];
      if (h.inline) buf.push(h.inline);
    } else if (h?.marked && /^\s*(h[1-6]\.|#{1,6}\s)/.test(line)) {
      flush();            // a different heading ends the current section
      current = undefined;
    } else if (current) {
      buf.push(line);
    }
  }
  flush();
  return out;
}

const trunc = (s: string, n: number): string => (s.length > n ? s.slice(0, n) + '\n…[truncated]' : s);

function pickCustomField(issue: JiraIssue, field: Field): string | undefined {
  for (const [name, value] of Object.entries(issue.namedCustomFields ?? {})) {
    const pattern = FIELD_PATTERNS.find(([f]) => f === field)![1];
    if (pattern.test(name) && value?.trim() && !/^(n\/?a|none|null|-+|tbd|unknown)\.?$/i.test(value.trim())) return value.trim();
  }
  return undefined;
}

/** Stack-trace-looking text from {code} blocks, description or comments. */
function findStackTrace(issue: JiraIssue): string | undefined {
  const sources = [issue.description, ...issue.comments.map((c) => c.body)];
  const blocks: string[] = [];
  for (const src of sources) {
    if (!src) continue;
    for (const m of src.matchAll(/\{(?:code|noformat)[^}]*\}([\s\S]*?)\{(?:code|noformat)\}/g)) {
      if (/Exception|Error|\sat\s[\w$.]+\(/.test(m[1])) blocks.push(m[1].trim());
    }
    for (const m of src.matchAll(/(^|\n)((?:[\w.$]+(?:Exception|Error)[^\n]*\n)(?:\s*(?:at\s|Caused by:|\.\.\.)[^\n]*\n?){2,})/g)) {
      blocks.push(m[2].trim());
    }
  }
  return blocks.length ? trunc([...new Set(blocks)].slice(0, 3).join('\n\n'), 8000) : undefined;
}

function guessEnvironment(issue: JiraIssue): SRInput['environment'] {
  const envField = Object.entries(issue.namedCustomFields ?? {})
    .find(([n]) => /environment/i.test(n))?.[1] ?? '';
  const hay = `${envField} ${issue.labels.join(' ')} ${issue.summary}`.toLowerCase();
  if (/pre[- ]?prod/.test(hay)) return 'pre-production';
  if (/\bstag(e|ing)\b/.test(hay)) return 'staging';
  if (/\b(prod|production|customer site|live)\b/.test(hay)) return 'production';
  if (/\b(test|qa)\b/.test(hay)) return 'test';
  // SRs come from customers, so default to production rather than unknown.
  return issue.issueType?.toLowerCase().includes('support') || /^SR-/i.test(issue.key) ? 'production' : 'unknown';
}

/** Build the tool's input form values from everything Jira knows about the issue. */
export function issueToSR(issue: JiraIssue): SRInput {
  const sections = parseDescriptionSections(issue.description);
  const pick = (f: Field) => pickCustomField(issue, f) ?? sections[f];

  const context: string[] = [];
  if (issue.components.length)      context.push(`Components: ${issue.components.join(', ')}`);
  if (issue.affectsVersions.length) context.push(`Affects versions: ${issue.affectsVersions.join(', ')}`);
  if (issue.fixVersions.length)     context.push(`Fix versions: ${issue.fixVersions.join(', ')}`);
  if (issue.labels.length)          context.push(`Labels: ${issue.labels.join(', ')}`);
  context.push(`Status: ${issue.status}${issue.resolution ? ` (${issue.resolution})` : ''} · Priority: ${issue.priority}`);
  if (issue.linkedIssues.length) {
    context.push('Linked issues:\n' + issue.linkedIssues.map((l) => `- ${l.key} (${l.linkType}) ${l.summary} [${l.status}]`).join('\n'));
  }
  if (issue.attachments.length) context.push('Attachments (not downloaded): ' + issue.attachments.join('; '));
  if (issue.comments.length) {
    context.push('Recent comments (newest first):\n' + issue.comments.slice(0, 5)
      .map((c) => `- ${c.author} (${c.created.slice(0, 10)}): ${trunc(c.body.replace(/\s+/g, ' '), 500)}`).join('\n'));
  }

  const sr: SRInput = {
    jiraKey: issue.key,
    title: issue.summary,
    description: issue.description,
    customerImpact: pick('customerImpact'),
    stepsToReproduce: pick('stepsToReproduce'),
    expectedBehavior: pick('expectedBehavior'),
    actualBehavior: pick('actualBehavior'),
    logsOrStackTrace: pick('logsOrStackTrace') ?? findStackTrace(issue),
    environment: guessEnvironment(issue),
    additionalContext: context.join('\n'),
  };
  // Drop empties so the UI only reports fields that were really populated.
  for (const k of Object.keys(sr) as Array<keyof SRInput>) if (!sr[k]) delete sr[k];
  return sr;
}
