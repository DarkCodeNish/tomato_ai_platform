import { useState } from 'react'
import { setAdminToken } from './lib/api'
import ApiKeysPage from './pages/ApiKeysPage'
import BudgetsPage from './pages/BudgetsPage'
import EvaluationsPage from './pages/EvaluationsPage'
import OverviewPage from './pages/OverviewPage'
import PromptsPage from './pages/PromptsPage'
import ProvidersPage from './pages/ProvidersPage'
import RefundAgentPage from './pages/RefundAgentPage'
import TeamsPage from './pages/TeamsPage'
import TracingPage from './pages/TracingPage'

type PageId =
  | 'overview'
  | 'teams'
  | 'api-keys'
  | 'providers'
  | 'budgets'
  | 'prompts'
  | 'evaluations'
  | 'tracing'
  | 'refund-agent'

const NAV_ITEMS: { id: PageId; label: string }[] = [
  { id: 'overview', label: 'Overview' },
  { id: 'teams', label: 'Teams' },
  { id: 'api-keys', label: 'API Keys' },
  { id: 'providers', label: 'Providers' },
  { id: 'budgets', label: 'Budgets' },
  { id: 'prompts', label: 'Prompt Registry' },
  { id: 'evaluations', label: 'Evaluations' },
  { id: 'tracing', label: 'Tracing' },
  { id: 'refund-agent', label: 'Refund Agent' },
]

export default function App() {
  const [page, setPage] = useState<PageId>('overview')
  const [token, setToken] = useState('')

  const handleTokenChange = (value: string) => {
    setToken(value)
    setAdminToken(value)
  }

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col md:flex-row">
      <aside className="w-full md:w-64 shrink-0 border-b md:border-b-0 md:border-r border-slate-800 bg-slate-900/60 p-4 space-y-6">
        <div>
          <h1 className="text-xl font-bold text-rose-400">Tomato AI</h1>
          <p className="text-xs text-slate-400">LLM Gateway Control Plane</p>
        </div>

        <nav className="grid grid-cols-2 md:grid-cols-1 gap-1">
          {NAV_ITEMS.map((item) => (
            <button
              key={item.id}
              onClick={() => setPage(item.id)}
              className={`text-left px-3 py-2 rounded-lg text-sm transition ${
                page === item.id
                  ? 'bg-rose-600 text-white font-medium'
                  : 'text-slate-300 hover:bg-slate-800'
              }`}
            >
              {item.label}
            </button>
          ))}
        </nav>

        <div className="pt-4 border-t border-slate-800 space-y-1.5">
          <label className="text-[11px] uppercase tracking-wide text-slate-400">
            Admin Token (optional)
          </label>
          <input
            type="password"
            value={token}
            onChange={(e) => handleTokenChange(e.target.value)}
            placeholder="X-Admin-Token"
            className="w-full rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs"
          />
        </div>
      </aside>

      <main className="flex-1 p-6 md:p-8 max-w-6xl w-full mx-auto">
        {page === 'overview' && <OverviewPage />}
        {page === 'teams' && <TeamsPage />}
        {page === 'api-keys' && <ApiKeysPage />}
        {page === 'providers' && <ProvidersPage />}
        {page === 'budgets' && <BudgetsPage />}
        {page === 'prompts' && <PromptsPage />}
        {page === 'evaluations' && <EvaluationsPage />}
        {page === 'tracing' && <TracingPage />}
        {page === 'refund-agent' && <RefundAgentPage />}
      </main>
    </div>
  )
}
