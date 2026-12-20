// The brief as the form holds it (strings for every field), and back to the API's PostBrief.
import type { Brief } from '../api/client'

export type BriefDraft = {
  brandId: string
  topic: string
  platform: Brief['platform']
  format: NonNullable<Brief['format']>
  goal: NonNullable<Brief['goal']>
  notes: string
}

export const emptyBrief = (brandId = ''): BriefDraft =>
  ({ brandId, topic: '', platform: 'instagram', format: 'text', goal: 'engagement', notes: '' })

export const briefReady = (d: BriefDraft) => !!d.brandId && d.topic.trim().length >= 3

export const toBrief = (d: BriefDraft): Brief =>
  ({ topic: d.topic.trim(), platform: d.platform, format: d.format, goal: d.goal, notes: d.notes.trim() || null })

export function fromBrief(brandId: string, b: Brief): BriefDraft {
  return { brandId, topic: b.topic, platform: b.platform, format: b.format ?? 'text', goal: b.goal ?? 'engagement',
           notes: b.notes ?? '' }
}
