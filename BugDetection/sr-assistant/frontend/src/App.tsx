import { useState } from 'react';
import Header, { View } from './components/Header';
import SRInputPanel from './components/SRInputPanel';
import AnalysisReport from './components/AnalysisReport';
import HistoryPanel from './components/HistoryPanel';
import SettingsPanel from './components/SettingsPanel';
import { AnalyzeResponse } from './types';

export default function App() {
  const [view, setView] = useState<View>('investigate');
  const [analysis, setAnalysis] = useState<AnalyzeResponse | null>(null);

  function open(result: AnalyzeResponse) {
    setAnalysis(result);
    setView('report');
    window.scrollTo({ top: 0 });
  }

  return (
    <div className="min-h-screen flex flex-col">
      <Header view={view} onNavigate={setView} hasReport={analysis !== null} />

      <main className="flex-1 mx-auto w-full max-w-5xl px-5 py-8">
        {/* Keep the form mounted so a half-filled ticket survives a trip to History or Settings. */}
        <div hidden={view !== 'investigate'}><SRInputPanel onComplete={open} /></div>
        {view === 'report' && analysis && (
          <AnalysisReport analysis={analysis} onNewAnalysis={() => setView('investigate')} />
        )}
        {view === 'history' && <HistoryPanel onOpen={open} />}
        {view === 'settings' && <SettingsPanel />}
      </main>

      <footer className="border-t border-line py-4 text-center text-xs text-gray-600">
        Read-only against your code and Jira. Nothing is posted to a ticket unless you confirm.
      </footer>
    </div>
  );
}
