import * as fs from 'fs';
import * as path from 'path';
import { CitationCheck } from '../../types';
import { Sandbox } from '../tools/Sandbox';

const CITATION = /([A-Za-z0-9_./\-]+\.(?:java|sql|xml|properties|ya?ml|json|tsx?|js|md|sh)):(\d+)(?:-(\d+))?/g;

/**
 * Check every `path:line` citation in the report against the workspace so the reader can see
 * which evidence is real and which was hallucinated. Models often cite abbreviated paths
 * ("...dukev3/DukeMethodV3.java:130" or just "DukeMethodV3.java:130"), so when the exact path
 * does not resolve we fall back to a unique match on the file's trailing path segments.
 */
export function validateCitations(markdown: string, sandbox: Sandbox): CitationCheck {
  const seen = new Set<string>();
  const invalid: string[] = [];
  let verified = 0;
  const lineCache = new Map<string, number>();
  let index: Map<string, string[]> | undefined;

  const lines = (abs: string): number => {
    if (!lineCache.has(abs)) lineCache.set(abs, fs.readFileSync(abs, 'utf-8').split(/\r?\n/).length);
    return lineCache.get(abs)!;
  };

  const locate = (file: string): string | undefined => {
    const cleaned = file.split('\\').join('/').replace(/^\.{2,}\/?/, '');
    try {
      const abs = sandbox.resolve(cleaned);
      if (fs.existsSync(abs) && fs.statSync(abs).isFile()) return abs;
    } catch { /* fall through to suffix search */ }
    if (!index) {
      index = new Map();
      sandbox.walk(sandbox.root, (f) => {
        const base = path.basename(f);
        index!.set(base, [...(index!.get(base) ?? []), f]);
        return true;
      });
    }
    const suffix = cleaned.split('/').filter(Boolean);
    const candidates = (index.get(suffix[suffix.length - 1]) ?? [])
      .filter((f) => f.split(path.sep).join('/').endsWith(suffix.join('/')));
    return candidates.length === 1 ? candidates[0] : undefined;
  };

  for (const m of markdown.matchAll(CITATION)) {
    const [whole, file, line] = m;
    if (seen.has(whole)) continue;
    seen.add(whole);
    const abs = locate(file);
    const ok = !!abs && Number(line) >= 1 && Number(line) <= lines(abs);
    if (ok) verified++; else invalid.push(whole);
  }
  return { total: seen.size, verified, invalid };
}

export function citationWarning(c: CitationCheck): string {
  if (!c.invalid.length) return '';
  return `\n\n---\n> **Citation check:** ${c.verified}/${c.total} citations verified. `
    + `Could not verify (file or line not found, or ambiguous – treat as unverified): ${c.invalid.map((i) => `\`${i}\``).join(', ')}`;
}
