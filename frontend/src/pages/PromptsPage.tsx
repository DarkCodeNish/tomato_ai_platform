import { useEffect, useState } from 'react'
import { Banner, EmptyState, LoadingState, PageCard } from '../components/UI'
import { ENDPOINTS, apiRequest } from '../lib/api'

interface PromptRecord {
  id: string
  name: string
  description: string
  active_version: number | null
  previous_version: number | null
}

export default function PromptsPage() {
  const [prompts, setPrompts] = useState<PromptRecord[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [success, setSuccess] = useState<string | null>(null)
  const [name, setName] = useState('')
  const [template, setTemplate] = useState('Hello {{name}}, status is {{status}}.')

  const load = async () => {
    setLoading(true)
    setError(null)
    try {
      setPrompts(await apiRequest<PromptRecord[]>(`${ENDPOINTS.controlPlane}/v1/prompts`))
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load prompts')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void load()
  }, [])

  const createPrompt = async () => {
    if (!name.trim()) {
      setError('Prompt name is required.')
      return
    }
    setError(null)
    setSuccess(null)
    try {
      const p = await apiRequest<PromptRecord>(`${ENDPOINTS.controlPlane}/v1/prompts`, {
        method: 'POST',
        body: JSON.stringify({ name: name.trim(), description: '' }),
      })
      await apiRequest(`${ENDPOINTS.controlPlane}/v1/prompts/${p.id}/versions`, {
        method: 'POST',
        body: JSON.stringify({ template }),
      })
      setName('')
      setSuccess(`Created prompt "${p.name}" with v1.`)
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to create prompt')
    }
  }

  const rollback = async (id: string) => {
    setError(null)
    setSuccess(null)
    try {
      await apiRequest(`${ENDPOINTS.controlPlane}/v1/prompts/${id}/rollback`, { method: 'POST' })
      setSuccess('Rolled back to previous active version.')
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Rollback failed')
    }
  }

  return (
    <PageCard
      title="Prompt Registry"
      description="Create versioned prompts, inspect active versions, promote, and roll back without redeployment."
    >
      <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
        <input
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="Prompt name"
          className="rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
        />
        <input
          value={template}
          onChange={(e) => setTemplate(e.target.value)}
          placeholder="Template with {{variables}}"
          className="rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
        />
        <button
          onClick={() => void createPrompt()}
          className="rounded bg-rose-600 px-4 py-2 text-sm font-medium hover:bg-rose-500"
        >
          Create Prompt (v1)
        </button>
      </div>
      {error && <Banner kind="error" message={error} />}
      {success && <Banner kind="success" message={success} />}
      {loading ? (
        <LoadingState />
      ) : prompts.length === 0 ? (
        <EmptyState message="No prompts registered yet." />
      ) : (
        <div className="space-y-3">
          {prompts.map((p) => (
            <div key={p.id} className="rounded-lg border border-slate-800 bg-slate-950 p-4 flex items-center justify-between">
              <div>
                <h3 className="font-semibold">{p.name}</h3>
                <p className="text-xs text-slate-400">
                  Active: v{p.active_version ?? '—'} • Previous: v{p.previous_version ?? '—'}
                </p>
              </div>
              {p.previous_version !== null && (
                <button
                  onClick={() => void rollback(p.id)}
                  className="text-xs rounded border border-slate-700 px-3 py-1 hover:bg-slate-800"
                >
                  Rollback
                </button>
              )}
            </div>
          ))}
        </div>
      )}
    </PageCard>
  )
}
