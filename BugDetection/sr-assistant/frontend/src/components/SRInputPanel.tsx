import { useEffect, useRef, useState, FormEvent, ChangeEvent } from 'react';
import axios from 'axios';
import { analyzeSRStream, buildFormData, fetchJiraIssue, importJiraXml } from '../services/api';
import { AnalyzeResponse, JiraIssue, SRInput } from '../types';
import RunProgress, { Step } from './RunProgress';

interface Props {
  onComplete: (result: AnalyzeResponse) => void;
}

const ENV_OPTIONS: Array<{ value: NonNullable<SRInput['environment']>; label: string }> = [
  { value: 'production',     label: 'Production' },
  { value: 'pre-production', label: 'Pre-production' },
  { value: 'staging',        label: 'Staging' },
  { value: 'test',           label: 'Test' },
  { value: 'unknown',        label: 'Unknown' },
];

const FIELD_LABELS: Record<string, string> = {
  title: 'title', description: 'description', customerImpact: 'customer impact',
  stepsToReproduce: 'steps to reproduce', expectedBehavior: 'expected behavior',
  actualBehavior: 'actual behavior', logsOrStackTrace: 'logs and stack trace',
  additionalContext: 'additional context',
};

/** Accepts SR-1234 or a full browse URL. */
function normalizeKey(raw: string): string {
  const fromUrl = /\/browse\/([A-Z][A-Z0-9_]+-\d+)/i.exec(raw);
  return (fromUrl ? fromUrl[1] : raw).trim().toUpperCase();
}

const hasContent = (sr: SRInput) => !!(sr.jiraKey?.trim() || sr.title?.trim() || sr.description?.trim() || sr.logsOrStackTrace?.trim());

export default function SRInputPanel({ onComplete }: Props) {
  const [sr, setSR] = useState<SRInput>({ environment: 'production' });
  const [quick, setQuick] = useState(true);
  const [detailsOpen, setDetailsOpen] = useState(false);
  const [jiraLoading, setJiraLoading] = useState(false);
  const [jiraIssue, setJiraIssue] = useState<JiraIssue | null>(null);
  const [jiraError, setJiraError] = useState('');
  const [offline, setOffline] = useState(false);
  const xmlRef = useRef<HTMLInputElement>(null);
  const [filled, setFilled] = useState<string[]>([]);
  const [running, setRunning] = useState(false);
  const [steps, setSteps] = useState<Step[]>([]);
  const [status, setStatus] = useState('');
  const [startedAt, setStartedAt] = useState(0);
  const [error, setError] = useState('');
  const abortRef = useRef<AbortController | null>(null);
  const prdFileRef = useRef<HTMLInputElement>(null);
  const logsFileRef = useRef<HTMLInputElement>(null);
  const keyRef = useRef<HTMLInputElement>(null);

  useEffect(() => { keyRef.current?.focus(); }, []);

  function set(field: keyof SRInput) {
    return (e: ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) =>
      setSR((prev) => ({ ...prev, [field]: e.target.value }));
  }

  async function loadFromJira() {
    const key = normalizeKey(sr.jiraKey ?? '');
    if (!key) return;
    setSR((prev) => ({ ...prev, jiraKey: key }));
    setJiraLoading(true);
    setJiraError('');
    try {
      const issue = await fetchJiraIssue(key);
      setJiraIssue(issue);
      const suggested = issue.suggestedSR ?? { title: issue.summary, description: issue.description };
      setSR((prev) => ({ ...prev, ...suggested, jiraKey: key }));
      setFilled(Object.entries(suggested)
        .filter(([k, v]) => !!v && k in FIELD_LABELS)
        .map(([k]) => FIELD_LABELS[k]));
      setDetailsOpen(true);
    } catch (e) {
      const msg = axios.isAxiosError(e)
        ? (e.response?.data as Record<string, string>)?.error ?? e.message
        : (e as Error).message;
      setJiraError(msg);
    } finally {
      setJiraLoading(false);
    }
  }

  async function importXml(file: File) {
    setJiraError('');
    try {
      const issue = await importJiraXml(file);
      setJiraIssue(issue);
      const suggested = issue.suggestedSR ?? { title: issue.summary, description: issue.description };
      setSR((prev) => ({ ...prev, ...suggested, jiraKey: issue.key }));
      setFilled(Object.entries(suggested).filter(([k, v]) => !!v && k in FIELD_LABELS).map(([k]) => FIELD_LABELS[k]));
      setOffline(true);
      setDetailsOpen(true);
    } catch (e) {
      const msg = axios.isAxiosError(e) ? (e.response?.data as Record<string, string>)?.error ?? e.message : (e as Error).message;
      setError(`Could not import that file: ${msg}`);
    } finally {
      if (xmlRef.current) xmlRef.current.value = '';
    }
  }

  async function investigate(e?: FormEvent) {
    e?.preventDefault();
    if (running || !hasContent(sr)) return;
    const key = normalizeKey(sr.jiraKey ?? '');
    const payload = { ...sr, jiraKey: key || undefined };
    setSR(payload);
    setError('');
    setSteps([]);
    setStatus('Starting…');
    setStartedAt(Date.now());
    setRunning(true);
    const controller = new AbortController();
    abortRef.current = controller;
    try {
      const fd = buildFormData(payload, prdFileRef.current?.files?.[0], logsFileRef.current?.files?.[0], quick, offline);
      const result = await analyzeSRStream(fd, {
        onStatus: setStatus,
        onTool: (t) => setSteps((prev) => [...prev, { step: t.step, name: t.name, input: t.input }]),
      }, controller.signal);
      onComplete(result);
    } catch (err) {
      if ((err as Error).name === 'AbortError') setError('Stopped. Nothing was posted to Jira.');
      else setError((err as Error).message || 'The investigation failed.');
    } finally {
      setRunning(false);
      abortRef.current = null;
    }
  }

  const disabled = running || !hasContent(sr);

  return (
    <div className="space-y-6">
      {/* Start */}
      <form onSubmit={investigate} className="card p-6 sm:p-8">
        <h1 className="text-3xl leading-tight">Investigate a ticket</h1>
        <p className="mt-2 text-gray-700 max-w-2xl">
          Enter an SR key. The assistant reads the ticket, searches the DoseWatch code, and proposes a likely cause and fix, with file and line evidence.
        </p>

        <div className="mt-6 flex flex-col sm:flex-row gap-3">
          <input
            ref={keyRef}
            className="input text-lg py-3 flex-1"
            placeholder="SR-6822 or a Jira link"
            value={sr.jiraKey ?? ''}
            onChange={(e) => { setOffline(false); set('jiraKey')(e); }}
            aria-label="Jira issue key"
            autoComplete="off"
            spellCheck={false}
          />
          <button type="submit" className="btn-primary px-8 py-3 text-base" disabled={disabled}>
            {running ? 'Investigating…' : 'Investigate'}
          </button>
        </div>

        <div className="mt-4 flex flex-wrap items-center gap-x-6 gap-y-3">
          <fieldset className="flex rounded-md border border-line overflow-hidden text-sm" aria-label="Depth">
            {[
              { v: true, title: 'Quick triage', note: 'about 2 minutes' },
              { v: false, title: 'Full analysis', note: '10 minutes or more' },
            ].map((o) => (
              <label key={o.title} className={`cursor-pointer px-4 py-2 ${quick === o.v ? 'bg-brand text-white' : 'bg-white hover:bg-surface'}`}>
                <input type="radio" name="depth" className="sr-only" checked={quick === o.v} onChange={() => setQuick(o.v)} />
                <span className="font-semibold">{o.title}</span>
                <span className={`ml-2 text-xs ${quick === o.v ? 'text-white/85' : 'text-gray-600'}`}>{o.note}</span>
              </label>
            ))}
          </fieldset>
          <label className="flex items-center gap-2 text-sm">
            <span className="font-semibold">Environment</span>
            <select className="input !w-auto !py-2" value={sr.environment ?? 'production'} onChange={set('environment')}>
              {ENV_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
            </select>
          </label>
        </div>

        <p className="mt-4 text-sm text-gray-700">
          {offline ? (
            <>
              <span className="chip-turquoise mr-2">Imported from XML</span>
              Jira will not be contacted for {sr.jiraKey}.{' '}
              <button type="button" className="text-brand font-semibold underline" onClick={() => { setOffline(false); }}>Use live Jira instead</button>
            </>
          ) : (
            <>
              Jira unreachable, or have an exported ticket?{' '}
              <button type="button" className="text-brand font-semibold underline" onClick={() => xmlRef.current?.click()}>Import a Jira XML export</button>
            </>
          )}
          <input ref={xmlRef} type="file" accept=".xml,text/xml" className="sr-only" aria-label="Jira XML export"
            onChange={(e) => { const f = e.target.files?.[0]; if (f) void importXml(f); }} />
        </p>

        {error && (
          <div role="alert" className="mt-5 border-l-4 border-accent-coral bg-surface px-4 py-3 text-sm">
            <p className="font-semibold">Could not complete the investigation</p>
            <p className="mt-0.5 break-words">{error}</p>
          </div>
        )}
      </form>

      {running && (
        <RunProgress steps={steps} status={status} startedAt={startedAt} quick={quick} onCancel={() => abortRef.current?.abort()} />
      )}

      {/* Details */}
      <section className="card">
        <button
          type="button"
          onClick={() => setDetailsOpen((o) => !o)}
          aria-expanded={detailsOpen}
          className="w-full flex items-center justify-between px-6 py-4 text-left"
        >
          <span>
            <span className="font-semibold">Ticket details and evidence</span>
            <span className="block text-sm text-gray-600">
              {filled.length ? `Filled from Jira: ${filled.join(', ')}.` : 'Optional. Add logs, stack traces or context the ticket does not contain.'}
            </span>
          </span>
          <span className="text-brand font-semibold text-sm">{detailsOpen ? 'Hide' : 'Show'}</span>
        </button>

        {detailsOpen && (
          <div className="border-t border-line px-6 py-6 space-y-6">
            <div className="flex flex-wrap items-center gap-3">
              <button type="button" className="btn-secondary" onClick={loadFromJira} disabled={jiraLoading || !sr.jiraKey?.trim()}>
                {jiraLoading ? 'Loading…' : 'Load fields from Jira'}
              </button>
              {jiraIssue && (
                <span className="text-sm">
                  <span className="chip-green mr-2">{jiraIssue.status}</span>
                  <b>{jiraIssue.key}</b> {jiraIssue.summary}
                  <span className="text-gray-600">
                    {' '}· {jiraIssue.comments.length} comments · {jiraIssue.linkedIssues.length} links · {jiraIssue.attachments.length} attachments
                  </span>
                </span>
              )}
              {jiraError && <span className="text-sm"><span className="chip-coral mr-2">Jira</span>{jiraError}</span>}
            </div>

            <div>
              <label className="label" htmlFor="title">Title</label>
              <input id="title" className="input" value={sr.title ?? ''} onChange={set('title')} />
            </div>
            <div>
              <label className="label" htmlFor="description">Description</label>
              <textarea id="description" className="textarea min-h-[110px]" value={sr.description ?? ''} onChange={set('description')} />
            </div>

            <div className="grid gap-5 md:grid-cols-2">
              <div>
                <label className="label" htmlFor="impact">Customer impact</label>
                <textarea id="impact" className="textarea min-h-[90px]" value={sr.customerImpact ?? ''} onChange={set('customerImpact')} />
              </div>
              <div>
                <label className="label" htmlFor="steps">Steps to reproduce</label>
                <textarea id="steps" className="textarea min-h-[90px]" value={sr.stepsToReproduce ?? ''} onChange={set('stepsToReproduce')} />
              </div>
              <div>
                <label className="label" htmlFor="expected">Expected behavior</label>
                <textarea id="expected" className="textarea min-h-[90px]" value={sr.expectedBehavior ?? ''} onChange={set('expectedBehavior')} />
              </div>
              <div>
                <label className="label" htmlFor="actual">Actual behavior</label>
                <textarea id="actual" className="textarea min-h-[90px]" value={sr.actualBehavior ?? ''} onChange={set('actualBehavior')} />
              </div>
            </div>

            <div>
              <label className="label" htmlFor="logs">Logs or stack trace</label>
              <textarea id="logs" className="textarea min-h-[130px] text-xs" placeholder="Paste the exception or log excerpt. Stack traces are mapped to source files automatically."
                value={sr.logsOrStackTrace ?? ''} onChange={set('logsOrStackTrace')} />
              <p className="hint mt-1.5">Or upload a file: <input ref={logsFileRef} type="file" accept=".txt,.log,.xml,.json" className="text-xs" /></p>
            </div>

            <div className="grid gap-5 md:grid-cols-2">
              <div>
                <label className="label" htmlFor="code">Code snippets</label>
                <textarea id="code" className="textarea min-h-[90px] text-xs" value={sr.codeSnippets ?? ''} onChange={set('codeSnippets')} />
              </div>
              <div>
                <label className="label" htmlFor="schema">Database schema or SQL</label>
                <textarea id="schema" className="textarea min-h-[90px] text-xs" value={sr.dbSchema ?? ''} onChange={set('dbSchema')} />
              </div>
            </div>

            <div>
              <label className="label" htmlFor="prd">Design or requirements text</label>
              <textarea id="prd" className="textarea min-h-[70px]" value={sr.prdDocument ?? ''} onChange={set('prdDocument')} />
              <p className="hint mt-1.5">Or upload a file: <input ref={prdFileRef} type="file" accept=".txt,.md" className="text-xs" /></p>
            </div>

            <div>
              <label className="label" htmlFor="context">Additional context</label>
              <textarea id="context" className="textarea min-h-[90px]" value={sr.additionalContext ?? ''} onChange={set('additionalContext')} />
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
