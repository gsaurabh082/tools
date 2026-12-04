import { useEffect, useState } from 'react';

export interface Step {
  step: number;
  name: string;
  input: Record<string, unknown>;
}

interface Props {
  steps: Step[];
  status: string;
  startedAt: number;
  quick: boolean;
  onCancel: () => void;
}

/** Turn a raw tool call into a sentence a person can follow. */
export function describeStep(s: Step): { verb: string; target: string } {
  const raw = String(s.input.file_path ?? s.input.path ?? s.input.pattern ?? s.input.name ?? s.input.symbol ?? s.input.table ?? s.input.jql ?? s.input.key ?? '');
  const tail = raw.split('project').pop() ?? raw;
  const target = tail.split('\\').join('/').replace(/^\/+/, '').slice(0, 110);
  const name = s.name.toLowerCase();
  if (name === 'read' || name === 'read_file') return { verb: 'Reading', target };
  if (name === 'grep' || name === 'find_usages') return { verb: 'Searching code for', target: String(s.input.pattern ?? s.input.symbol ?? target).slice(0, 110) };
  if (name === 'glob' || name === 'find_files') return { verb: 'Finding files', target: String(s.input.pattern ?? s.input.name ?? target).slice(0, 110) };
  if (name === 'read_migrations') return { verb: 'Checking migrations for', target };
  if (name === 'git_log') return { verb: 'Reading history of', target };
  if (name === 'search_jira' || name === 'get_jira_issue') return { verb: 'Looking up in Jira', target };
  if (name === 'list_repos') return { verb: 'Listing repositories', target: '' };
  return { verb: s.name, target };
}

function clock(ms: number): string {
  const total = Math.floor(ms / 1000);
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`;
}

export default function RunProgress({ steps, status, startedAt, quick, onCancel }: Props) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(t);
  }, []);

  const shown = steps.slice(-8);
  const limit = quick ? 10 : 40;
  const pct = Math.min(95, Math.round((steps.length / limit) * 100));

  return (
    <section className="card p-6" aria-live="polite" aria-label="Investigation progress">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg">Investigating</h2>
          <p className="text-sm text-gray-700">{status || 'Working…'}</p>
        </div>
        <div className="flex items-center gap-4">
          <span className="font-mono text-sm" aria-label="Elapsed time">{clock(now - startedAt)}</span>
          <button type="button" className="btn-secondary" onClick={onCancel}>Stop</button>
        </div>
      </div>

      <div className="mt-4 h-1.5 w-full rounded bg-line" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
        <div className="h-1.5 rounded bg-brand transition-all duration-500" style={{ width: `${Math.max(pct, 4)}%` }} />
      </div>

      <ol className="mt-5 space-y-2">
        {shown.length === 0 && <li className="text-sm text-gray-600">Reading the ticket…</li>}
        {shown.map((s, i) => {
          const d = describeStep(s);
          const latest = i === shown.length - 1;
          return (
            <li key={s.step} className="step-in flex items-start gap-3 text-sm">
              <span className={`mt-1.5 w-2 h-2 rounded-full shrink-0 ${latest ? 'bg-brand animate-pulse' : 'bg-accent-green'}`} aria-hidden="true" />
              <span className="min-w-0">
                <span className="font-semibold">{d.verb}</span>{' '}
                <span className="font-mono text-[13px] text-gray-800 break-all">{d.target}</span>
              </span>
            </li>
          );
        })}
      </ol>
      <p className="mt-4 hint">{steps.length} step{steps.length === 1 ? '' : 's'} so far. Everything here is read-only.</p>
    </section>
  );
}
