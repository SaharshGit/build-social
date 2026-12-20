// New / edit schedule: the New post form's fields, plus when to build it (India time).
import { useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'
import type { Schedule, ScheduleIn } from '../api/client'
import { useRuns, useSaveSchedule, useSchedule } from '../api/hooks'
import BriefFields from '../components/BriefFields'
import { type BriefDraft, briefReady, emptyBrief, fromBrief, toBrief } from '../lib/brief'
import { ErrorBox, Loading } from '../components/common'
import { averageBuildCost, buildsPerMonth, DAY_LETTERS, DAY_NAMES, money, times, ZONE } from '../lib/schedule'

type Timing = { repeat: 'once' | 'weekly'; runAt: string; weekdays: number[]; time: string }

/** An ISO time as the value of a datetime-local input ("2026-12-25T10:00"), in India time. */
function indiaInput(iso: string): string {
  const parts = Object.fromEntries(new Intl.DateTimeFormat('en-CA', {
    timeZone: ZONE, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
    hourCycle: 'h23',
  }).formatToParts(new Date(iso)).map((p) => [p.type, p.value]))
  return `${parts.year}-${parts.month}-${parts.day}T${parts.hour}:${parts.minute}`
}

const tomorrowAt10 = () => indiaInput(new Date(Date.now() + 86_400_000).toISOString()).slice(0, 11) + '10:00'

export default function ScheduleForm() {
  const { scheduleId } = useParams()
  const existing = useSchedule(scheduleId)
  if (scheduleId && existing.isLoading) return <Loading what="Loading schedule" />
  if (existing.error) return <ErrorBox error={existing.error} />
  // key: a fresh form (fresh state) once the schedule being edited has loaded
  return <Form key={existing.data?.id ?? 'new'} existing={existing.data} />
}

function Form({ existing }: { existing?: Schedule }) {
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const save = useSaveSchedule(existing?.id)
  const runs = useRuns()
  const [name, setName] = useState(existing?.name ?? '')
  const [earliest] = useState(() => indiaInput(new Date().toISOString())) // the datetime picker's minimum
  const [draft, setDraft] = useState<BriefDraft>(() =>
    existing ? fromBrief(existing.brand_id, existing.brief) : emptyBrief(params.get('brand') ?? ''))
  const [timing, setTiming] = useState<Timing>(() => ({
    repeat: (existing?.repeat as Timing['repeat']) ?? 'weekly',
    runAt: existing?.run_at ? indiaInput(existing.run_at) : tomorrowAt10(),
    weekdays: existing?.weekdays ?? [0],
    time: existing?.time_of_day ?? '09:00',
  }))
  const setT = (patch: Partial<Timing>) => setTiming({ ...timing, ...patch })
  const toggleDay = (d: number) =>
    setT({ weekdays: timing.weekdays.includes(d) ? timing.weekdays.filter((x) => x !== d) : [...timing.weekdays, d] })

  const timingReady = timing.repeat === 'once' ? !!timing.runAt : timing.weekdays.length > 0 && !!timing.time
  const perBuild = averageBuildCost(runs.data ?? [])
  const builds = buildsPerMonth(timing.repeat, timing.weekdays)

  function submit() {
    const body: ScheduleIn = {
      brand_id: draft.brandId, name: name.trim() || null, brief: toBrief(draft), repeat: timing.repeat,
      // No offset: the API reads it as India time.
      run_at: timing.repeat === 'once' ? timing.runAt : null,
      weekdays: timing.repeat === 'weekly' ? timing.weekdays : [],
      time_of_day: timing.repeat === 'weekly' ? timing.time : null,
    }
    save.mutate(body, { onSuccess: (s) => navigate(`/scheduled/${s.id}`) })
  }

  return (
    <section className="page">
      <p className="breadcrumb small muted">
        <Link to="/scheduled">Scheduled</Link>
        {existing && <> / <Link to={`/scheduled/${existing.id}`}>{existing.name}</Link></>}
        {' '}/ {existing ? 'Edit' : 'New schedule'}
      </p>
      <h1>{existing ? 'Edit schedule' : 'New schedule'}</h1>
      <form className="schedule-form" onSubmit={(e) => { e.preventDefault(); submit() }}>
        <div className="form">
          <label>
            Name (optional)
            <input value={name} onChange={(e) => setName(e.target.value)} maxLength={200}
                   placeholder="e.g. Weekend specials. Leave empty to use the topic" />
          </label>
          <BriefFields value={draft} onChange={setDraft} sections />

          <h3 className="form-section">3. When</h3>
          <div className="segmented" role="radiogroup" aria-label="Once or repeat">
            {(['once', 'weekly'] as const).map((r) => (
              <button key={r} type="button" role="radio" aria-checked={timing.repeat === r}
                      className={timing.repeat === r ? 'on' : ''} onClick={() => setT({ repeat: r })}>
                {r === 'once' ? 'Once' : 'Repeat'}
              </button>
            ))}
          </div>
          {timing.repeat === 'weekly' ? (
            <div className="when-row">
              {DAY_LETTERS.map((letter, d) => (
                <button key={d} type="button" title={DAY_NAMES[d]} aria-pressed={timing.weekdays.includes(d)}
                        className={`day${timing.weekdays.includes(d) ? ' on' : ''}`} onClick={() => toggleDay(d)}>
                  {letter}
                </button>
              ))}
              <span className="muted">at</span>
              <input type="time" value={timing.time} onChange={(e) => setT({ time: e.target.value })} required />
              <span className="muted">IST</span>
            </div>
          ) : (
            <div className="when-row">
              <input type="datetime-local" value={timing.runAt} onChange={(e) => setT({ runAt: e.target.value })}
                     min={earliest} required />
              <span className="muted">IST</span>
            </div>
          )}
          {timing.repeat === 'weekly' && timing.weekdays.length === 0 && (
            <p className="warn small">Choose at least one day.</p>
          )}

          <div className="form-actions">
            <button className="btn btn-primary" disabled={!briefReady(draft) || !timingReady || save.isPending}>
              {save.isPending ? 'Saving…' : existing ? 'Save schedule' : 'Create schedule'}
            </button>
            <Link className="btn" to={existing ? `/scheduled/${existing.id}` : '/scheduled'}>Cancel</Link>
          </div>
          {save.error && <ErrorBox error={save.error} />}
        </div>

        <aside className="schedule-side">
          <h3 className="form-section">4. Cost</h3>
          <div className="card">
            <p style={{ margin: 0 }}>
              {timing.repeat === 'once' ? 'One post' : `About ${Math.round(builds)} posts a month`}
            </p>
            <p className="muted small" style={{ margin: '0.3rem 0 0' }}>
              {perBuild
                ? <>about {money(times(perBuild, builds))}{timing.repeat === 'once' ? '' : ' a month'}, from the
                    average of your recent builds ({money(perBuild)} each)</>
                : 'No finished builds yet to estimate from.'}
            </p>
          </div>
          <p className="muted small">
            Each build is an ordinary new post: it shows in Pipelines and waits in Reviews for a person.
            Later builds are told how earlier ones opened, so posts don't repeat.
          </p>
        </aside>
      </form>
    </section>
  )
}
