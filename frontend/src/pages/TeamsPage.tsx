import { useEffect, useState } from 'react'
import { Banner, EmptyState, LoadingState, PageCard } from '../components/UI'
import { ENDPOINTS, apiRequest } from '../lib/api'

interface TeamStats {
  team_id: string
  name: string
  budget_inr: number
  spent_inr: number
  remaining_inr: number
  tokens_used: number
}

export default function TeamsPage() {
  const [teams, setTeams] = useState<TeamStats[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [success, setSuccess] = useState<string | null>(null)
  const [name, setName] = useState('')
  const [budget, setBudget] = useState('1000')
  const [rpm, setRpm] = useState('60')

  const load = async () => {
    setLoading(true)
    setError(null)
    try {
      const data = await apiRequest<TeamStats[]>(`${ENDPOINTS.controlPlane}/v1/teams`)
      setTeams(data)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load teams')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void load()
  }, [])

  const createTeam = async () => {
    if (!name.trim()) {
      setError('Team name is required.')
      return
    }
    setError(null)
    setSuccess(null)
    try {
      const res = await apiRequest<{ team: TeamStats; api_key: string }>(
        `${ENDPOINTS.controlPlane}/v1/teams`,
        {
          method: 'POST',
          body: JSON.stringify({
            name: name.trim(),
            budget_inr: Number(budget) || 1000,
            rpm: Number(rpm) || 60,
          }),
        },
      )
      setName('')
      setSuccess(`Created team "${res.team.name}". Initial API key (shown once): ${res.api_key}`)
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to create team')
    }
  }

  return (
    <div className="space-y-4">
      <PageCard title="Teams Management" description="Create teams and manage INR budgets and usage.">
        <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Team name"
            className="rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
          />
          <input
            type="number"
            value={budget}
            onChange={(e) => setBudget(e.target.value)}
            placeholder="Budget (INR)"
            className="rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
          />
          <input
            type="number"
            value={rpm}
            onChange={(e) => setRpm(e.target.value)}
            placeholder="RPM limit"
            className="rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
          />
          <button
            onClick={() => void createTeam()}
            className="rounded bg-rose-600 px-4 py-2 text-sm font-medium hover:bg-rose-500"
          >
            Create Team
          </button>
        </div>
        {error && <Banner kind="error" message={error} />}
        {success && <Banner kind="success" message={success} />}
        {loading ? (
          <LoadingState />
        ) : teams.length === 0 ? (
          <EmptyState message="No teams found. Create your first team above." />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-800 text-slate-400">
                <tr>
                  <th className="py-2 pr-4">Team</th>
                  <th className="py-2 pr-4">Budget (INR)</th>
                  <th className="py-2 pr-4">Spent (INR)</th>
                  <th className="py-2 pr-4">Remaining</th>
                  <th className="py-2">Tokens Used</th>
                </tr>
              </thead>
              <tbody>
                {teams.map((t) => (
                  <tr key={t.team_id} className="border-b border-slate-800/60">
                    <td className="py-2 pr-4 font-medium">{t.name}</td>
                    <td className="py-2 pr-4">₹{t.budget_inr.toFixed(2)}</td>
                    <td className="py-2 pr-4">₹{t.spent_inr.toFixed(4)}</td>
                    <td className="py-2 pr-4">₹{t.remaining_inr.toFixed(4)}</td>
                    <td className="py-2">{t.tokens_used}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </PageCard>
    </div>
  )
}
