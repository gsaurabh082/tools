import * as fs from 'fs';
import * as path from 'path';
import { AnalyzeResponse } from '../../types';

const DIR = path.join(__dirname, '../../../data/analyses');

export interface AnalysisSummary {
  analysisId: string;
  jiraKey?: string;
  timestamp: string;
  file: string;
  model?: string;
  durationMs?: number;
  citations?: { verified: number; total: number };
  /** First line of the summary, for the history list. */
  headline?: string;
}

const safe = (s: string): string => s.replace(/[^A-Za-z0-9_-]/g, '_');

export function saveAnalysis(a: AnalyzeResponse): void {
  fs.mkdirSync(DIR, { recursive: true });
  const base = `${safe(a.jiraKey ?? 'adhoc')}-${a.timestamp.replace(/[:.]/g, '-')}-${a.analysisId.slice(0, 8)}`;
  fs.writeFileSync(path.join(DIR, `${base}.json`), JSON.stringify(a, null, 2), 'utf-8');
  fs.writeFileSync(path.join(DIR, `${base}.md`), a.rawMarkdown, 'utf-8');
}

export function listAnalyses(jiraKey?: string): AnalysisSummary[] {
  if (!fs.existsSync(DIR)) return [];
  return fs.readdirSync(DIR)
    .filter((f) => f.endsWith('.json'))
    .map((file): AnalysisSummary | undefined => {
      try {
        const a = JSON.parse(fs.readFileSync(path.join(DIR, file), 'utf-8')) as AnalyzeResponse;
        const headline = (a.report?.summary ?? '').replace(/\s+/g, ' ').trim().slice(0, 180);
        return {
          analysisId: a.analysisId, jiraKey: a.jiraKey, timestamp: a.timestamp, file,
          model: a.meta?.model, durationMs: a.meta?.durationMs,
          citations: a.citations ? { verified: a.citations.verified, total: a.citations.total } : undefined,
          headline,
        };
      } catch { return undefined; }
    })
    .filter((x): x is AnalysisSummary => !!x && (!jiraKey || x.jiraKey === jiraKey))
    .sort((a, b) => b.timestamp.localeCompare(a.timestamp));
}

export function loadAnalysis(analysisId: string): AnalyzeResponse | undefined {
  const hit = listAnalyses().find((a) => a.analysisId === analysisId);
  if (!hit) return undefined;
  return JSON.parse(fs.readFileSync(path.join(DIR, hit.file), 'utf-8')) as AnalyzeResponse;
}
