// The brief's fields (brand, topic, platform, format, goal, notes): the New post form and the schedule form
// both use them, so a schedule builds exactly what the New post form would.
import { Link } from 'react-router'
import type { Brief } from '../api/client'
import type { BriefDraft } from '../lib/brief'
import { useBrand, useBrands } from '../api/hooks'
import { ErrorBox, Loading } from './common'

const GOALS = ['engagement', 'awareness', 'sales', 'community'] as const

/** `sections`: show the fields under the schedule form's numbered headings instead of as one block. */
export default function BriefFields({ value, onChange, sections = false }: {
  value: BriefDraft
  onChange: (next: BriefDraft) => void
  sections?: boolean
}) {
  const brands = useBrands()
  const chosen = useBrand(value.brandId)
  const set = <K extends keyof BriefDraft>(key: K, v: BriefDraft[K]) => onChange({ ...value, [key]: v })
  const needsKit = value.format === 'single_image' && !!chosen.data && !chosen.data.profile.design

  if (brands.isLoading) return <Loading what="Loading brands" />
  if (brands.error) return <ErrorBox error={brands.error} />

  const brand = (
    <label>
      Brand
      <select value={value.brandId} onChange={(e) => set('brandId', e.target.value)} required>
        <option value="">Choose a brand…</option>
        {(brands.data ?? []).map((b) => (
          <option key={b.id} value={b.id}>{b.name} ({b.market})</option>
        ))}
      </select>
    </label>
  )
  const platform = (
    <label>
      Platform
      <select value={value.platform} onChange={(e) => set('platform', e.target.value as Brief['platform'])}>
        <option value="instagram">Instagram</option>
        <option value="linkedin">LinkedIn</option>
      </select>
    </label>
  )
  const topic = (
    <label>
      Topic
      <input value={value.topic} onChange={(e) => set('topic', e.target.value)}
             placeholder="e.g. onion hair oil for winter hair care" required />
    </label>
  )
  const formatAndGoal = (
    <>
      <label>
        Format
        <select value={value.format} onChange={(e) => set('format', e.target.value as BriefDraft['format'])}>
          <option value="text">Text post</option>
          <option value="single_image">Single image</option>
        </select>
      </label>
      <label>
        Goal
        <select value={value.goal} onChange={(e) => set('goal', e.target.value as BriefDraft['goal'])}>
          {GOALS.map((g) => <option key={g} value={g}>{g}</option>)}
        </select>
      </label>
    </>
  )
  const kitWarning = needsKit && (
    <p className="warn small">
      {chosen.data!.profile.name} has no look & feel yet, so its image can't be designed.{' '}
      <Link to={`/brands/${value.brandId}?tab=look`}>Add its colours and fonts first</Link>. The caption will still be written.
    </p>
  )
  const notes = (
    <label>
      Notes (optional)
      <textarea rows={2} value={value.notes} onChange={(e) => set('notes', e.target.value)}
                placeholder="Anything the post must mention or avoid" />
    </label>
  )

  if (sections) {
    return (
      <>
        <h3 className="form-section">1. Brand and platform</h3>
        <div className="form-row">{brand}{platform}</div>
        <h3 className="form-section">2. What to post about</h3>
        {topic}
        <div className="form-row">{formatAndGoal}</div>
        {kitWarning}
        {notes}
      </>
    )
  }
  return (
    <>
      {brand}
      {topic}
      <div className="form-row">{platform}{formatAndGoal}</div>
      {kitWarning}
      {notes}
    </>
  )
}
