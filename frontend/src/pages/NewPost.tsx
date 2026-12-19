import { useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router'
import { useStartRun } from '../api/hooks'
import BriefFields from '../components/BriefFields'
import { briefReady, emptyBrief, toBrief } from '../lib/brief'
import { ErrorBox } from '../components/common'

/** Start a pipeline run: the API answers at once, then the run page shows live progress. */
export default function NewPost() {
  const start = useStartRun()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  // "Controlled inputs": each field's value lives in React state and the input shows it.
  const [draft, setDraft] = useState(() => emptyBrief(params.get('brand') ?? '')) // preselected from a brand's page

  return (
    <section className="page">
      <h1>New post</h1>
      <p className="muted">Research, plan, write and review a post. Takes about 15–60 seconds.</p>
      <form
        className="form"
        onSubmit={(e) => {
          e.preventDefault()
          start.mutate({ brandId: draft.brandId, brief: toBrief(draft) },
                       { onSuccess: (run) => navigate(`/runs/${run.id}`) })
        }}
      >
        <BriefFields value={draft} onChange={setDraft} />
        <button className="btn btn-primary" disabled={!briefReady(draft) || start.isPending}>
          {start.isPending ? 'Starting…' : 'Create post'}
        </button>
        {start.error && <ErrorBox error={start.error} />}
      </form>
    </section>
  )
}
