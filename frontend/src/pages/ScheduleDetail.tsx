// One schedule: what it builds and when, its controls, and every build it has started.
import { Link, useNavigate, useParams } from 'react-router'
import { useBrandNames, useSchedule, useScheduleActions, useScheduleRuns } from '../api/hooks'
import { ErrorBox, Loading } from '../components/common'
import { PLATFORM_LABELS } from '../lib/format'
import { describeWhen, inIndia, lastResult } from '../lib/schedule'
import { PipelineRow } from './Pipelines'

const STATE_LABELS = { active: 'On', paused: 'Paused', finished: 'Done' } as const

export default function ScheduleDetail() {
  const { scheduleId = '' } = useParams()
  const schedule = useSchedule(scheduleId)
  const runs = useScheduleRuns(scheduleId)
  const { setActive, runNow, remove } = useScheduleActions(scheduleId)
  const brandNames = useBrandNames()
  const navigate = useNavigate()

  if (schedule.isLoading) return <Loading what="Loading schedule" />
  if (schedule.error) return <ErrorBox error={schedule.error} />
  if (!schedule.data) return null
  const s = schedule.data
  const b = s.brief
  const busy = setActive.isPending || runNow.isPending || remove.isPending

  return (
    <section className="page">
      <p className="breadcrumb small muted"><Link to="/scheduled">Scheduled</Link> / {s.name}</p>
      <div className="detail-header">
        <h1>{s.name}</h1>
        <span className={`badge ${s.state === 'active' ? 'badge-ok' : 'badge-muted'}`}>{STATE_LABELS[s.state]}</span>
        <span className="spacer" />
        <button className="btn btn-small" disabled={busy} onClick={() => runNow.mutate()}
                title="Build one post from this schedule now; the next scheduled time stays">
          {runNow.isPending ? 'Starting…' : 'Run now'}
        </button>
        {s.state !== 'finished' && (
          <button className="btn btn-small" disabled={busy} onClick={() => setActive.mutate(!s.active)}>
            {s.active ? 'Pause' : 'Resume'}
          </button>
        )}
        <Link className="btn btn-small" to={`/scheduled/${s.id}/edit`}>Edit</Link>
        <button className="btn btn-small btn-danger" disabled={busy}
                onClick={() => {
                  if (confirm(`Delete “${s.name}”? The posts it built stay.`))
                    remove.mutate(undefined, { onSuccess: () => navigate('/scheduled') })
                }}>
          Delete
        </button>
      </div>

      <div className="card schedule-summary">
        <p className="schedule-line" style={{ marginTop: 0 }}>
          {[brandNames[s.brand_id], PLATFORM_LABELS[b.platform] ?? b.platform,
            b.format === 'single_image' ? 'single image' : 'text post', b.goal, describeWhen(s)].filter(Boolean).join(' · ')}
        </p>
        <p><strong>Topic:</strong> {b.topic}</p>
        {b.notes && <p><strong>Notes:</strong> {b.notes}</p>}
        <p className="muted small" style={{ marginBottom: 0 }}>
          {s.state === 'active' && <>Next run: {inIndia(s.next_run_at)} IST · </>}
          {s.state === 'finished' && <>Its one build has run · </>}
          {s.state === 'paused' && <>Paused · </>}
          {lastResult(s)}
        </p>
        {s.last_error && <p className="warn small">It was paused because a build couldn't start: {s.last_error}</p>}
      </div>
      {(runNow.error || setActive.error || remove.error) && (
        <ErrorBox error={runNow.error ?? setActive.error ?? remove.error} />
      )}

      <h2>Builds</h2>
      {runs.isLoading && <Loading what="Loading builds" />}
      {runs.error && <ErrorBox error={runs.error} />}
      {runs.data && runs.data.length === 0 && (
        <p className="muted">No builds yet. The first one starts at the next run, or press Run now.</p>
      )}
      <div className="card-list">
        {(runs.data ?? []).map((r) => (
          <PipelineRow key={r.id} run={r} brand={brandNames[r.brand_id]} source="from this schedule" />
        ))}
      </div>
    </section>
  )
}
