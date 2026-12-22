import { useEffect, useState } from 'react'
import { Banner, EmptyState, LoadingState, PageCard } from '../components/UI'
import { ENDPOINTS, apiRequest } from '../lib/api'

interface BudgetRow {
  team_id: string
  name: string
  budget_inr: number
  spent_inr: number
  utilization_pct: number
  tokens_used: number
  token_limit: number | null
  rpm_limit: number
  alert: boolean
}

export default function BudgetsPage() {
  const [rows, setRows] = useState<BudgetRow[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    void (async () => {
      try {
        setRows(await apiRequest<BudgetRow[]>(`${ENDPOINTS.controlPlane}/v1/budgets`))
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Failed to load budgets')
      } finally {
        setLoading(false)
      }
    })()
  }, [])

  return (
    <PageCard
      title="Budget Management"
      description="Monitor team INR budgets, token usage, RPM limits, and ≥80% utilization alerts."
    >
      {error && <Banner kind="error" message={error} />}
      {loading ? (
        <LoadingState />
      ) : rows.length === 0 ? (
        <EmptyState message="No team budgets configured yet." />
      ) : (
        <div className="space-y-3">
          {rows.map((r) => (
            <div key={r.team_id} className="rounded-lg border border-slate-800 bg-slate-950 p-4 space-y-2">
              <div className="flex items-center justify-between">
                <span className="font-medium">{r.name}</span>
                {r.alert && (
                  <span className="text-xs px-2 py-0.5 rounded bg-rose-950 text-rose-300 border border-rose-800">
                    Budget Alert ({r.utilization_pct}%)
                  </span>
                )}
              </div>
              <div className="h-2 rounded bg-slate-800 overflow-hidden">
                <div
                  className={`h-full ${r.alert ? 'bg-rose-500' : 'bg-emerald-500'}`}
                  style={{ width: `${Math.min(100, r.utilization_pct)}%` }}
                />
              </div>
              <p className="text-xs text-slate-400">
                ₹{r.spent_inr.toFixed(4)} / ₹{r.budget_inr.toFixed(2)} • Tokens: {r.tokens_used}
                {r.token_limit ? ` / ${r.token_limit}` : ''} • RPM: {r.rpm_limit}
              </p>
            </div>
          ))}
        </div>
      )}
    </PageCard>
  )
}
