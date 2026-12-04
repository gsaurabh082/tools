import { JiraIssue } from '../../types';

/**
 * Parses a Jira "XML view" export of one issue (the RSS-style file from Issue > Export > XML) into the
 * same JiraIssue shape the live Jira client returns, so an SR can be analysed offline or when Jira is
 * unreachable. Dependency-free on purpose: the format is flat and stable enough for targeted extraction.
 */

const ENTITIES: Record<string, string> = { lt: '<', gt: '>', quot: '"', apos: "'", amp: '&', nbsp: ' ' };

function decodeEntities(s: string): string {
  return s
    .replace(/&#(\d+);/g, (_m, n: string) => String.fromCodePoint(Number(n)))
    .replace(/&#x([0-9a-f]+);/gi, (_m, n: string) => String.fromCodePoint(parseInt(n, 16)))
    .replace(/&([a-z]+);/gi, (m, name: string) => ENTITIES[name.toLowerCase()] ?? m);
}

const cdata = (s: string): string => s.replace(/<!\[CDATA\[([\s\S]*?)\]\]>/g, '$1');

/** Jira exports rendered HTML (entity-escaped). Turn it into readable plain text. */
export function htmlToText(escaped: string): string {
  const html = decodeEntities(cdata(escaped));
  return decodeEntities(
    html
      .replace(/<br\s*\/?>/gi, '\n')
      .replace(/<\/(p|div|h[1-6]|tr)>/gi, '\n\n')
      .replace(/<li[^>]*>/gi, '\n- ')
      .replace(/<\/?(ul|ol|table|tbody|thead)[^>]*>/gi, '\n')
      .replace(/<\/t[dh]>/gi, ' | ')
      .replace(/<[^>]+>/g, ''),
  )
    .replace(/[ \t]+\n/g, '\n')
    .replace(/\n{3,}/g, '\n\n')
    .trim();
}

function tag(block: string, name: string): string {
  const m = new RegExp(`<${name}(?:\\s[^>]*)?>([\\s\\S]*?)</${name}>`, 'i').exec(block);
  return m ? htmlToText(m[1]) : '';
}

function attr(block: string, name: string, attribute: string): string {
  const m = new RegExp(`<${name}\\b([^>]*)>`, 'i').exec(block);
  if (!m) return '';
  const a = new RegExp(`${attribute}="([^"]*)"`, 'i').exec(m[1]);
  return a ? decodeEntities(a[1]) : '';
}

function all(block: string, name: string): string[] {
  return [...block.matchAll(new RegExp(`<${name}(?:\\s[^>]*)?>([\\s\\S]*?)</${name}>`, 'gi'))].map((m) => htmlToText(m[1]));
}

const isoOrRaw = (s: string): string => {
  const d = new Date(s);
  return Number.isNaN(d.getTime()) ? s : d.toISOString();
};

export function parseJiraXml(xml: string): JiraIssue {
  const item = /<item>([\s\S]*?)<\/item>/i.exec(xml)?.[1];
  if (!item) throw new Error('This does not look like a Jira XML issue export (no <item> found).');

  const key = attr(item, 'key', 'id') ? tag(item, 'key') : tag(item, 'key');
  if (!key) throw new Error('The export has no issue key.');

  const comments = [...item.matchAll(/<comment\b([^>]*)>([\s\S]*?)<\/comment>/gi)].map((m) => ({
    id: /id="([^"]*)"/.exec(m[1])?.[1] ?? '',
    author: decodeEntities(/author="([^"]*)"/.exec(m[1])?.[1] ?? 'Unknown'),
    created: isoOrRaw(decodeEntities(/created="([^"]*)"/.exec(m[1])?.[1] ?? '')),
    body: htmlToText(m[2]).slice(0, 3000),
  })).reverse().slice(0, 30); // newest first, like the live client

  const linkedIssues = [...item.matchAll(/<issuelinktype\b[\s\S]*?<\/issuelinktype>/gi)].flatMap((block) => {
    const type = tag(block[0], 'outwardlinks') ? attr(block[0], 'outwardlinks', 'description') : tag(block[0], 'name');
    return [...block[0].matchAll(/<issuekey\b[^>]*>([^<]+)<\/issuekey>/gi)].map((k) => ({
      linkType: type || 'relates to', key: k[1].trim(), summary: '', status: '', issueType: '',
    }));
  });

  const namedCustomFields: Record<string, string> = {};
  for (const m of item.matchAll(/<customfield\b[^>]*>([\s\S]*?)<\/customfield>/gi)) {
    const name = tag(m[1], 'customfieldname');
    const values = all(m[1], 'customfieldvalue').filter(Boolean);
    const value = values.join(', ').slice(0, 2000);
    if (name && value && !/^(not set|none|n\/a)$/i.test(value)) namedCustomFields[name] = value;
  }

  return {
    key,
    summary: tag(item, 'summary'),
    description: tag(item, 'description'),
    issueType: tag(item, 'type'),
    priority: tag(item, 'priority'),
    status: tag(item, 'status'),
    resolution: tag(item, 'resolution') || undefined,
    resolutionDate: tag(item, 'resolved') ? isoOrRaw(tag(item, 'resolved')) : undefined,
    reporter: tag(item, 'reporter'),
    assignee: tag(item, 'assignee') || undefined,
    created: isoOrRaw(tag(item, 'created')),
    updated: isoOrRaw(tag(item, 'updated')),
    labels: all(item, 'label'),
    components: all(item, 'component'),
    fixVersions: all(item, 'fixVersion'),
    affectsVersions: all(item, 'version'),
    subTasks: [],
    attachments: [...item.matchAll(/<attachment\b([^>]*)\/?>/gi)].map((m) => {
      const name = decodeEntities(/name="([^"]*)"/.exec(m[1])?.[1] ?? '');
      const size = Number(/size="(\d+)"/.exec(m[1])?.[1] ?? 0);
      return `${name} (${size < 1024 ? `${size} B` : `${Math.round(size / 1024)} KB`}, not downloaded)`;
    }),
    linkedIssues,
    comments,
    namedCustomFields,
  };
}
