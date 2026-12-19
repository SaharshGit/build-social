// Scheduled: post briefs built again on a timetable. Each build goes through Reviews like any other post.
import { Link } from 'react-router'
import type { Schedule } from '../api/client'
import { useBrandNames, useRuns, useScheduleActions, useSchedules } from '../api/hooks'
import { ErrorBox, Loading } from '../components/common'
import { PLATFORM_LABELS } from '../lib/format'
import { averageBuildCost, buildsPerMonth, describeWhen, inIndia, lastResult, money, times } from '../lib/schedule'

export default function Scheduled() {
  const schedules = useSchedules()
  const brandNames = useBrandNames()
  const runs = useRuns()
  const perBuild = averageBuildCost(runs.data ?? [])

  return (
    <section className="page">
      <div className="detail-header">
        <h1>Scheduled</h1>
        <span className="spacer" />
        <Link className="btn btn-primary" to="/scheduled/new">+ New schedule</Link>
      </div>
      <p className="subtitle">Posts that build themselves on a schedule. Each one waits in Reviews for a person.</p>

      {schedules.isLoading && <Loading what="Loading schedules" />}
      {schedules.error && <ErrorBox error={schedules.error} />}
      {schedules.data && schedules.data.length === 0 && (
        <div className="card soon">
          <p style={{ margin: 0 }}>
            No schedules yet. A schedule is a New post brief that builds again on the days and time you choose,
            in India time. <Link to="/scheduled/new">Create one</Link>.
          </p>
        </div>
      )}
      <div className="card-list">
        {(schedules.data ?? []).map((s) => (
          <ScheduleRow key={s.id} s={s} brand={brandNames[s.brand_id]} perBuild={perBuild} />
        ))}
      </div>

      <p className="muted small schedule-note">
        Builds start on time while the worker is running. Posting straight to Instagram and LinkedIn is coming
        later; until then, approved posts wait in Reviews, ready to post.
      </p>
    </section>
  )
}

function ScheduleRow({ s, brand, perBuild }: { s: Schedule; brand?: string; perBuild: Record<string, number> | null }) {
  const { setActive } = useScheduleActions(s.id)
  const platform = PLATFORM_LABELS[s.brief.platform] ?? s.brief.platform
  const meta: string[] = []
  if (s.state === 'paused') meta.push(s.last_error ? `Paused: ${s.last_error.slice(0, 100)}` : 'Paused')
  else if (s.state === 'finished') meta.push('Done: its one build has run')
  else meta.push(`Next run: ${inIndia(s.next_run_at)}`)
  meta.push(lastResult(s))
  if (s.state === 'active' && s.repeat === 'weekly' && perBuild)
    meta.push(`about ${money(times(perBuild, buildsPerMonth(s.repeat, s.weekdays)))} a month`)

  return (
    <div className={`card schedule-row${s.state !== 'active' ? ' inactive' : ''}`}>
      <div className="info">
        <Link to={`/scheduled/${s.id}`} className="pipeline-title">{s.name}</Link>
        <div className="schedule-line">
          {[brand, platform, describeWhen(s), `topic “${s.brief.topic}”`].filter(Boolean).join(' · ')}
        </div>
        <div className={`pipeline-meta${s.last_error ? ' bad' : ''}`}>{meta.filter(Boolean).join(' · ')}</div>
      </div>
      {s.state !== 'finished' && (
        <button role="switch" aria-checked={s.active} className={`switch${s.active ? ' on' : ''}`}
                title={s.active ? 'On: click to pause' : 'Paused: click to turn on'}
                disabled={setActive.isPending} onClick={() => setActive.mutate(!s.active)}>
          <span />
        </button>
      )}
    </div>
  )
}
