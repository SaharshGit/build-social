// Schedules in words, always in India time (the only time zone schedules use for now).
import type { Run, Schedule } from '../api/client'

export const ZONE = 'Asia/Kolkata'
export const DAY_NAMES = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'] // 0 = Monday
export const DAY_LETTERS = ['M', 'T', 'W', 'T', 'F', 'S', 'S']

/** "Mon 22 Dec, 6:00 pm", in India time whatever the browser's own zone. */
export function inIndia(iso: string | null | undefined, withYear = false): string {
  if (!iso) return ''
  return new Date(iso).toLocaleString('en-IN', {
    timeZone: ZONE, weekday: 'short', day: 'numeric', month: 'short', year: withYear ? 'numeric' : undefined,
    hour: 'numeric', minute: '2-digit',
  })
}

/** "18:00" -> "6:00 PM". */
export function clock(hhmm: string): string {
  const [h, m] = hhmm.split(':').map(Number)
  return `${h % 12 || 12}:${String(m).padStart(2, '0')} ${h < 12 ? 'AM' : 'PM'}`
}

function dayList(days: number[]): string {
  const d = [...days].sort()
  if (d.length === 7) return 'every day'
  if (d.join() === '0,1,2,3,4') return 'weekdays'
  if (d.join() === '5,6') return 'Saturday and Sunday'
  const names = d.map((i) => DAY_NAMES[i])
  return names.length === 1 ? `every ${names[0]}` : `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`
}

/** "every Monday at 9:00 AM IST", "weekdays at 6:00 PM IST", "once, on Thu 25 Dec 2026, 10:00 am IST". */
export function describeWhen(s: Pick<Schedule, 'repeat' | 'weekdays' | 'time_of_day' | 'run_at'>): string {
  if (s.repeat === 'once') return `once, on ${inIndia(s.run_at, true)} IST`
  return `${dayList(s.weekdays)} at ${clock(s.time_of_day ?? '00:00')} IST`
}

/** Builds a month: each chosen weekday comes round about 4.35 times. */
export function buildsPerMonth(repeat: string, weekdays: number[]): number {
  return repeat === 'once' ? 1 : (weekdays.length * 52) / 12
}

/** Average cost of one new-post build, per currency, from recent finished builds (null if none yet). */
export function averageBuildCost(runs: Run[]): Record<string, number> | null {
  const done = runs.filter((r) => r.kind === 'pipeline' && r.status === 'done' && Object.keys(r.cost).length)
  if (!done.length) return null
  const total: Record<string, number> = {}
  for (const r of done) for (const [cur, v] of Object.entries(r.cost)) total[cur] = (total[cur] ?? 0) + v
  return Object.fromEntries(Object.entries(total).map(([cur, v]) => [cur, v / done.length]))
}

/** "₹0.62 + $0.15": money to two decimals (cost lines elsewhere show three, for single runs). */
export function money(cost: Record<string, number>): string {
  const symbols: Record<string, string> = { INR: '₹', USD: '$' }
  return Object.entries(cost).map(([cur, v]) => `${symbols[cur] ?? cur + ' '}${v.toFixed(2)}`).join(' + ')
}

export const times = (cost: Record<string, number>, n: number) =>
  Object.fromEntries(Object.entries(cost).map(([cur, v]) => [cur, v * n]))

/** The latest build, in words: "building now", "last post: ready to post"… */
export function lastResult(s: Schedule): string {
  const r = s.last_run
  if (!r) return 'no builds yet'
  if (r.status === 'queued' || r.status === 'running') return 'building now'
  if (r.status === 'failed') return 'last build failed'
  return r.post_status ? `last post: ${POST_WORDS[r.post_status] ?? r.post_status}` : ''
}

const POST_WORDS: Record<string, string> = {
  pending: 'waiting in Reviews', approved: 'ready to post', rejected: 'rejected', posted: 'posted',
}
