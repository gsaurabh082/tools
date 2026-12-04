export type View = 'investigate' | 'report' | 'history' | 'settings';

interface Props {
  view: View;
  onNavigate: (view: View) => void;
  hasReport: boolean;
}

const TABS: Array<{ id: View; label: string }> = [
  { id: 'investigate', label: 'Investigate' },
  { id: 'report', label: 'Report' },
  { id: 'history', label: 'History' },
  { id: 'settings', label: 'Settings' },
];

export default function Header({ view, onNavigate, hasReport }: Props) {
  return (
    <header className="bg-brand text-white">
      <div className="mx-auto max-w-5xl px-5 flex items-center justify-between h-16">
        <button className="flex items-center gap-3 text-left" onClick={() => onNavigate('investigate')} aria-label="Go to Investigate">
          <span className="grid place-items-center w-9 h-9 rounded-md bg-white text-brand font-bold text-sm">SR</span>
          <span>
            <span className="block font-semibold leading-tight">DoseWatch SR assistant</span>
            <span className="block text-xs text-white/80 leading-tight">From ticket to root cause and fix</span>
          </span>
        </button>
        <nav className="flex items-center gap-1" aria-label="Main">
          {TABS.filter((t) => t.id !== 'report' || hasReport).map((t) => (
            <button
              key={t.id}
              onClick={() => onNavigate(t.id)}
              aria-current={view === t.id ? 'page' : undefined}
              className={`px-3.5 py-2 rounded-md text-sm font-semibold transition ${
                view === t.id ? 'bg-white text-brand' : 'text-white hover:bg-white/15'
              }`}
            >
              {t.label}
            </button>
          ))}
        </nav>
      </div>
    </header>
  );
}
