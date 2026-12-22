import { useEffect, useState } from 'react'
import { Banner, EmptyState, LoadingState, PageCard } from '../components/UI'
import { ENDPOINTS, apiRequest } from '../lib/api'

interface DatasetSummary {
  id: string
  name: string
  version: number
  examples: unknown[]
}

export default function EvaluationsPage() {
  const [datasets, setDatasets] = useState<DatasetSummary[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    void (async () => {
      try {
        setDatasets(await apiRequest<DatasetSummary[]>(`${ENDPOINTS.evalRunner}/v1/evals/datasets`))
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Failed to load datasets')
      } finally {
        setLoading(false)
      }
    })()
  }, [])

  return (
    <PageCard
      title="Evaluation Dashboard"
      description="Live datasets and comparison runs across prompt versions and models via Eval Runner (:8003)."
    >
      {error && <Banner kind="error" message={error} />}
      {loading ? (
        <LoadingState />
      ) : datasets.length === 0 ? (
        <EmptyState message="No evaluation datasets found. Create one via POST /v1/evals/datasets." />
      ) : (
        <div className="space-y-3">
          {datasets.map((d) => (
            <div key={d.id} className="rounded-lg border border-slate-800 bg-slate-950 p-4">
              <h3 className="font-semibold">{d.name}</h3>
              <p className="text-xs text-slate-400">
                Dataset v{d.version} • {d.examples.length} examples
              </p>
            </div>
          ))}
        </div>
      )}
    </PageCard>
  )
}
