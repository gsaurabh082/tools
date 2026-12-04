import axios from 'axios';
import { AnalysisSummary, AnalyzeResponse, AppSettings, JiraIssue, SRInput } from '../types';

const api = axios.create({ baseURL: '/api' });

export async function analyzeSR(formData: FormData): Promise<AnalyzeResponse> {
  const { data } = await api.post<AnalyzeResponse>('/analyze', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
    timeout: 300_000,
  });
  return data;
}

export interface ToolEvent { step: number; name: string; input: Record<string, unknown> }

/**
 * Streams an analysis over SSE so the UI can show live progress and real server errors
 * (axios hid them behind "Request failed with status code 500").
 */
export async function analyzeSRStream(
  formData: FormData,
  handlers: { onStatus?: (m: string) => void; onTool?: (t: ToolEvent) => void },
  signal?: AbortSignal,
): Promise<AnalyzeResponse> {
  const res = await fetch('/api/analyze/stream', { method: 'POST', body: formData, signal });
  if (!res.ok || !res.body) {
    let msg = `HTTP ${res.status}`;
    try { msg = ((await res.json()) as { error?: string }).error ?? msg; } catch { /* not JSON */ }
    throw new Error(msg);
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = '';
  let result: AnalyzeResponse | undefined;
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    let idx: number;
    while ((idx = buf.indexOf('\n\n')) >= 0) {
      const block = buf.slice(0, idx);
      buf = buf.slice(idx + 2);
      const event = /^event: (.*)$/m.exec(block)?.[1];
      const dataLine = /^data: (.*)$/m.exec(block)?.[1];
      if (!event || !dataLine) continue;
      const data = JSON.parse(dataLine);
      if (event === 'status') handlers.onStatus?.(data.message);
      else if (event === 'tool') handlers.onTool?.(data);
      else if (event === 'result') result = data as AnalyzeResponse;
      else if (event === 'error') throw new Error(data.error);
    }
  }
  if (!result) throw new Error('The analysis ended without a result (connection dropped). Try quick mode.');
  return result;
}

export async function listHistory(): Promise<AnalysisSummary[]> {
  const { data } = await api.get<AnalysisSummary[]>('/analyze/history');
  return data;
}

export async function loadAnalysis(id: string): Promise<AnalyzeResponse> {
  const { data } = await api.get<AnalyzeResponse>(`/analyze/history/${id}`);
  return data;
}

export async function importJiraXml(file: File): Promise<JiraIssue> {
  const fd = new FormData();
  fd.append('xml', file);
  const { data } = await api.post<JiraIssue>('/jira/import-xml', fd);
  return data;
}

export async function fetchJiraIssue(key: string): Promise<JiraIssue> {
  const { data } = await api.get<JiraIssue>(`/jira/${key.trim().toUpperCase()}`);
  return data;
}

export async function postJiraComment(jiraKey: string, analysis: AnalyzeResponse): Promise<void> {
  await api.post(`/jira/${jiraKey}/comment`, analysis);
}

export async function getSettings(): Promise<AppSettings> {
  const { data } = await api.get<AppSettings>('/settings');
  return data;
}

export async function saveSettings(settings: AppSettings): Promise<void> {
  await api.put('/settings', settings);
}

export async function testJiraConnection(): Promise<{ ok: boolean; serverInfo?: string; error?: string }> {
  const { data } = await api.get('/jira/test');
  return data;
}

export function buildFormData(sr: SRInput, prdFile?: File, logsFile?: File, quick = false, offline = false): FormData {
  const fd = new FormData();
  if (offline) fd.append('offline', 'true');
  if (quick) fd.append('quick', 'true');
  const fields: Array<keyof SRInput> = [
    'jiraKey', 'title', 'description', 'customerImpact', 'stepsToReproduce',
    'expectedBehavior', 'actualBehavior', 'logsOrStackTrace', 'prdDocument',
    'codeSnippets', 'dbSchema', 'environment', 'additionalContext',
  ];
  for (const field of fields) {
    const val = sr[field];
    if (val) fd.append(field, val);
  }
  if (prdFile)  fd.append('prdFile', prdFile);
  if (logsFile) fd.append('logsFile', logsFile);
  return fd;
}
