import { useEffect, useMemo, useState } from 'react';
import { listHistory, loadAnalysis } from '../services/api';
import { AnalysisSummary, AnalyzeResponse } from '../types';

interface Props {
  onOpen: (result: AnalyzeResponse) => void;
}

function ago(iso: string): string {
  const mins = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (mins < 1) return 'just now';
  if (mins < 60) return `${mins} min ago`;
  if (mins < 60 * 24) return `${Math.round(mins / 60)} h ago`;
  return new Date(iso).toLocaleDateString();
}

export default function HistoryPanel({ onOpen }: Props) {
  const [items, setItems] = useState<AnalysisSummary[] | null>(null);
  const [error, setError] = useState('');
  const [filter, setFilter] = useState('');
  const [opening, setOpening] = useState('');

  useEffect(() => {
    listHistory().then(setItems).catch((e: Error) => setError(e.message));
  }, []);

  const shown = useMemo(() => {
    const q = filter.trim().toLowerCase();
    return (items ?? []).filter((i) => !q || `${i.jiraKey ?? ''} ${i.headline ?? ''}`.toLowerCase().includes(q));
  }, [items, filter]);

  async function open(id: string) {
    setOpening(id);
    try {
      onOpen(await loadAnalysis(id));
    } catch (e) {
      setError((e as Error).message);
      setOpening('');
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-3xl leading-tight">History</h1>
          <p className="mt-1 text-gray-700">Past investigations are saved on this machine, so you can reopen one without running it again.</p>
        </div>
        <input className="input !w-64" placeholder="Filter by key or text" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filter history" />
      </div>

      {error && <div role="alert" className="border-l-4 border-accent-coral bg-surface px-4 py-3 text-sm">{error}</div>}
      {!items && !error && <p className="text-gray-600">Loading…</p>}
      {items && items.length === 0 && (
        <div className="card p-10 text-center">
          <p className="font-semibold">No investigations yet</p>
          <p className="text-sm text-gray-700 mt-1">Run one from the Investigate tab and it will appear here.</p>
        </div>
      )}

      <ul className="space-y-3">
        {shown.map((i) => {
          const c = i.citations;
          const tone = !c || c.total === 0 ? 'chip-gray' : c.verified === c.total ? 'chip-green' : c.verified === 0 ? 'chip-coral' : 'chip-yellow';
          return (
            <li key={i.analysisId} className="card p-4 flex items-start justify-between gap-4">
              <div className="min-w-0">
                <p className="flex flex-wrap items-center gap-2">
                  <b className="text-lg">{i.jiraKey ?? 'Ad hoc'}</b>
                  <span className={tone}>{c && c.total > 0 ? `${c.verified}/${c.total} citations` : 'no citations'}</span>
                  <span className="text-sm text-gray-600">{ago(i.timestamp)}{i.durationMs ? ` · ${Math.round(i.durationMs / 60000) || '<1'} min` : ''}{i.model ? ` · ${i.model}` : ''}</span>
                </p>
                {i.headline && <p className="mt-1 text-sm text-gray-800 line-clamp-2">{i.headline}</p>}
              </div>
              <button className="btn-secondary shrink-0" onClick={() => void open(i.analysisId)} disabled={opening === i.analysisId}>
                {opening === i.analysisId ? 'Opening…' : 'Open'}
              </button>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
