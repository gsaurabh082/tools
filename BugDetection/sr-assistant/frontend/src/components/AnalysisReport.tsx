import { ReactNode, useMemo, useState } from 'react';
import ReactMarkdown, { Components } from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { postJiraComment } from '../services/api';
import { AnalysisReport as Report, AnalyzeResponse } from '../types';
import { describeStep } from './RunProgress';

interface Props {
  analysis: AnalyzeResponse;
  onNewAnalysis: () => void;
}

const HEADLINE: Array<{ id: keyof Report; label: string }> = [
  { id: 'summary',           label: 'What is happening' },
  { id: 'rootCauseAnalysis', label: 'Most likely cause' },
  { id: 'recommendedFix',    label: 'Recommended fix' },
];

const MORE: Array<{ id: keyof Report; label: string }> = [
  { id: 'testPlan',            label: 'How to verify' },
  { id: 'openQuestions',       label: 'Still unknown' },
  { id: 'finalRecommendation', label: 'Final recommendation' },
  { id: 'fixOptions',          label: 'Fix options and trade-offs' },
  { id: 'implementationPlan',  label: 'Implementation plan' },
  { id: 'impactedModules',     label: 'Impacted modules' },
  { id: 'reproductionPlan',    label: 'How to reproduce' },
  { id: 'srUnderstanding',     label: 'Understanding of the ticket' },
  { id: 'prdMapping',          label: 'Requirements mapping' },
  { id: 'projectInventory',    label: 'Repositories involved' },
];

const CITATION = /^[\w./\\-]+\.(?:java|sql|xml|properties|ya?ml|json|tsx?|js|md|sh)(?::\d+(?:-\d+)?)?$/;

/** Verified / Inferred / Unknown become status chips; file:line code spans become copyable evidence chips. */
const components: Components = {
  strong({ children }) {
    const text = String(children);
    const tone = /^verified$/i.test(text) ? 'chip-green' : /^inferred$/i.test(text) ? 'chip-yellow' : /^unknown$/i.test(text) ? 'chip-coral' : '';
    return tone ? <span className={tone}>{text}</span> : <strong>{children}</strong>;
  },
  code({ children, className }) {
    const text = String(children).replace(/\n$/, '');
    if (!className && CITATION.test(text) && text.includes(':')) return <CitationChip text={text} />;
    return <code className={className}>{children}</code>;
  },
};

function CitationChip({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      title="Copy path"
      onClick={() => { void navigator.clipboard.writeText(text); setCopied(true); window.setTimeout(() => setCopied(false), 1200); }}
      className="inline font-mono text-[13px] px-1.5 py-0.5 rounded border border-line bg-surface hover:border-brand break-all text-left"
    >
      {copied ? 'Copied' : text}
    </button>
  );
}

function Markdown({ children }: { children: string }): ReactNode {
  return (
    <div className="prose-report">
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>{children}</ReactMarkdown>
    </div>
  );
}

function Collapsible({ label, children, defaultOpen = false, badge }: { label: string; children: ReactNode; defaultOpen?: boolean; badge?: ReactNode }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <section className="card">
      <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open}
        className="w-full flex items-center justify-between gap-3 px-5 py-3.5 text-left">
        <span className="font-semibold flex items-center gap-2">{label}{badge}</span>
        <span className="text-brand text-sm font-semibold">{open ? 'Hide' : 'Show'}</span>
      </button>
      {open && <div className="border-t border-line px-5 py-4">{children}</div>}
    </section>
  );
}

function minutes(ms: number): string {
  const s = Math.round(ms / 1000);
  return s < 90 ? `${s} s` : `${Math.round(s / 60)} min`;
}

export default function AnalysisReport({ analysis, onNewAnalysis }: Props) {
  const [posting, setPosting] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [postResult, setPostResult] = useState<{ ok: boolean; text: string } | null>(null);
  const [copied, setCopied] = useState(false);

  const { citations, meta } = analysis;
  const citeTone = !citations || citations.total === 0 ? 'chip-gray'
    : citations.verified === citations.total ? 'chip-green'
    : citations.verified === 0 ? 'chip-coral' : 'chip-yellow';
  const available = useMemo(() => MORE.filter((s) => analysis.report[s.id]?.trim()), [analysis]);

  async function post() {
    if (!analysis.jiraKey) return;
    setPosting(true);
    setPostResult(null);
    try {
      await postJiraComment(analysis.jiraKey, analysis);
      setPostResult({ ok: true, text: `Posted to ${analysis.jiraKey}.` });
    } catch (e) {
      setPostResult({ ok: false, text: (e as Error).message });
    } finally {
      setPosting(false);
      setConfirm(false);
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <button className="btn-ghost -ml-3 mb-1" onClick={onNewAnalysis}>← New investigation</button>
          <h1 className="text-3xl leading-tight flex flex-wrap items-center gap-3">
            {analysis.jiraKey ?? 'Investigation'}
            <span className={citeTone} title="Share of file:line citations that exist in your code">
              {citations && citations.total > 0 ? `${citations.verified} of ${citations.total} citations verified` : 'No code citations'}
            </span>
          </h1>
          <p className="mt-1 text-sm text-gray-700">
            {new Date(analysis.timestamp).toLocaleString()}
            {meta && <> · {meta.model} · {minutes(meta.durationMs)} · {analysis.trace?.length ?? 0} steps{meta.budgetExhausted ? ' · stopped at step limit' : ''}</>}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button className="btn-secondary" onClick={() => { void navigator.clipboard.writeText(analysis.rawMarkdown); setCopied(true); window.setTimeout(() => setCopied(false), 1500); }}>
            {copied ? 'Copied' : 'Copy as markdown'}
          </button>
          {analysis.jiraKey && !confirm && (
            <button className="btn-primary" onClick={() => setConfirm(true)} disabled={posting}>Post to Jira…</button>
          )}
          {analysis.jiraKey && confirm && (
            <span className="flex items-center gap-2 border border-brand rounded-md pl-3 pr-1 py-1 text-sm">
              Add this as a comment on <b>{analysis.jiraKey}</b>?
              <button className="btn-primary !py-1.5" onClick={post} disabled={posting}>{posting ? 'Posting…' : 'Post comment'}</button>
              <button className="btn-ghost" onClick={() => setConfirm(false)}>Cancel</button>
            </span>
          )}
        </div>
      </div>

      {postResult && (
        <div role="status" className={`border-l-4 bg-surface px-4 py-3 text-sm ${postResult.ok ? 'border-accent-green' : 'border-accent-coral'}`}>
          {postResult.text}
        </div>
      )}

      {citations && citations.invalid.length > 0 && (
        <div className="border-l-4 border-accent-yellow bg-surface px-4 py-3 text-sm">
          <p className="font-semibold">Check these citations before relying on them</p>
          <p className="mt-0.5 font-mono text-[13px] break-all">{citations.invalid.join('  ·  ')}</p>
        </div>
      )}

      {HEADLINE.map(({ id, label }) => {
        const body = analysis.report[id]?.trim();
        if (!body) return null;
        const accent = id === 'recommendedFix' ? 'border-l-brand' : 'border-l-line';
        return (
          <section key={id} className={`card border-l-4 ${accent} p-6`}>
            <h2 className="text-xl mb-2">{label}</h2>
            <Markdown>{body}</Markdown>
          </section>
        );
      })}

      {HEADLINE.every(({ id }) => !analysis.report[id]?.trim()) && (
        <section className="card p-6"><Markdown>{analysis.rawMarkdown}</Markdown></section>
      )}

      {available.length > 0 && (
        <div className="space-y-2">
          <h2 className="text-lg pt-2">More detail</h2>
          {available.map(({ id, label }) => (
            <Collapsible key={id} label={label} defaultOpen={id === 'testPlan' || id === 'openQuestions'}>
              <Markdown>{analysis.report[id]}</Markdown>
            </Collapsible>
          ))}
        </div>
      )}

      {analysis.trace && analysis.trace.length > 0 && (
        <Collapsible label="How it got here" badge={<span className="chip-gray">{analysis.trace.length} steps</span>}>
          <ol className="space-y-1.5 text-sm">
            {analysis.trace.map((t) => {
              const d = describeStep(t);
              return (
                <li key={t.step} className="flex gap-3">
                  <span className="w-6 text-right text-gray-500 shrink-0">{t.step}</span>
                  <span className="min-w-0"><b>{d.verb}</b> <span className="font-mono text-[13px] break-all">{d.target}</span>{t.isError && <span className="chip-coral ml-2">error</span>}</span>
                </li>
              );
            })}
          </ol>
        </Collapsible>
      )}

      <Collapsible label="Full markdown">
        <pre className="text-xs font-mono whitespace-pre-wrap overflow-auto max-h-[60vh]">{analysis.rawMarkdown}</pre>
      </Collapsible>
    </div>
  );
}
