// An approved post, ready to go out: download the image, copy the caption exactly as written, post it on the
// platform yourself, then mark it as posted (optionally with the live link). Direct publishing comes later;
// "posted" is the status it will use too.
import { useState } from 'react'
import { apiUrl, type Post } from '../api/client'
import { useMarkPosted } from '../api/hooks'
import { PLATFORM_LABELS, timeAgo } from '../lib/format'
import { PHONE, useMediaQuery } from '../lib/useMediaQuery'
import { BottomSheet, SheetItem } from './BottomSheet'
import { ErrorBox } from './common'
import { CopyIcon, DownloadIcon, MoreIcon } from './Icons'

/** Copy text; falls back to a hidden text area where the clipboard API isn't available (plain http). */
async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text)
    return true
  } catch {
    const area = document.createElement('textarea')
    area.value = text
    area.style.position = 'fixed'
    area.style.opacity = '0'
    document.body.appendChild(area)
    area.select()
    const ok = document.execCommand('copy')
    area.remove()
    return ok
  }
}

export default function ReadyToPost({ post }: { post: Post }) {
  const { mark, undo } = useMarkPosted(post.id)
  const [copied, setCopied] = useState<'yes' | 'failed' | null>(null)
  const [link, setLink] = useState(post.posted_url ?? '')
  const [editing, setEditing] = useState(false)
  const phone = useMediaQuery(PHONE)
  const [sheet, setSheet] = useState(false)

  if (post.status !== 'approved' && post.status !== 'posted') return null
  const platform = PLATFORM_LABELS[post.platform] ?? post.platform
  const img = post.image?.url ? post.image : null
  const caption = post.full_text
  const over = caption.length > post.caption_max
  // Instagram accepts only JPEG; LinkedIn takes either, and PNG keeps text crisp.
  const formats: Array<['jpeg' | 'png', string]> =
    post.platform === 'instagram' ? [['jpeg', 'Download JPEG'], ['png', 'PNG']] : [['png', 'Download PNG'], ['jpeg', 'JPEG']]

  const copy = async () => {
    setCopied((await copyText(caption)) ? 'yes' : 'failed')
    setTimeout(() => setCopied(null), 2500)
  }
  const save = () => mark.mutate(link.trim() || null, { onSuccess: () => setEditing(false) })
  const fileUrl = (format: 'jpeg' | 'png') => apiUrl(`${img!.url}&format=${format}&download=1`)
  const download = (format: 'jpeg' | 'png') => {
    const a = document.createElement('a')
    a.href = fileUrl(format)
    a.download = ''
    a.click()
  }

  return (
    <section className="card ready-to-post">
      <h2>{post.status === 'posted' ? `Posted on ${platform}` : `Ready to post on ${platform}`}</h2>
      {post.status === 'approved' && (
        <ol className="ready-steps small muted">
          {img && <li>Download the image</li>}
          <li>Copy the caption</li>
          <li>Post it on {platform}</li>
          <li>Mark it as posted here</li>
        </ol>
      )}

      {img && (
        <div className="ready-row download-row">
          {formats.map(([format, label], i) => (
            <a key={format} className={`btn ${i === 0 ? 'btn-primary' : ''} btn-small`}
               href={apiUrl(`${img.url}&format=${format}&download=1`)} download>{label}</a>
          ))}
          <span className="muted small">{img.width ?? 1080}×{img.height ?? 1350}</span>
        </div>
      )}

      <div className="ready-row copy-row">
        <button className="btn btn-small" onClick={copy}>
          {copied === 'yes' ? '✓ Copied' : copied === 'failed' ? 'Copy failed: select the text below' : 'Copy caption'}
        </button>
        <span className={`small ${over ? 'warn' : 'muted'}`}>
          {caption.length.toLocaleString()} / {post.caption_max.toLocaleString()} characters
        </span>
      </div>
      <pre className="caption-box">{caption}</pre>

      {post.status === 'posted' && !editing ? (
        <div className="ready-row">
          <span className="ok-text">✓ Posted {timeAgo(post.posted_at ?? null)}</span>
          {post.posted_url && (
            <a href={post.posted_url} target="_blank" rel="noopener noreferrer">View the post</a>
          )}
          <span className="spacer" />
          <button className="btn btn-small" onClick={() => setEditing(true)}>
            {post.posted_url ? 'Change link' : 'Add link'}
          </button>
          <button className="btn btn-small" disabled={undo.isPending} onClick={() => undo.mutate()}>
            Not posted after all
          </button>
        </div>
      ) : (
        <form className="ready-row" onSubmit={(e) => { e.preventDefault(); save() }}>
          <input type="url" className="ready-link" placeholder={`Link to the live post (optional)`}
                 value={link} onChange={(e) => setLink(e.target.value)} pattern="https://.*" />
          <button className="btn btn-primary btn-small" type="submit" disabled={mark.isPending}>
            {post.status === 'posted' ? 'Save link' : 'Mark as posted'}
          </button>
          {editing && <button className="btn btn-small" type="button" onClick={() => setEditing(false)}>Cancel</button>}
        </form>
      )}
      {(mark.error || undo.error) && <ErrorBox error={mark.error ?? undo.error} />}

      {/* Phones: the two things you do most, in a bar at the bottom within thumb reach; the rest behind ⋯ */}
      {phone && (
        <div className="ready-bar">
          {img && (
            <a className="btn btn-primary" href={fileUrl(formats[0][0])} download>
              <DownloadIcon /> Download
            </a>
          )}
          <button className="btn" onClick={copy}>
            <CopyIcon /> {copied === 'yes' ? 'Copied' : copied === 'failed' ? 'Copy failed' : 'Copy caption'}
          </button>
          <button className="bar-btn" onClick={() => setSheet(true)} aria-label="More"><MoreIcon /></button>
        </div>
      )}
      <BottomSheet open={sheet} onClose={() => setSheet(false)} title={`${platform} post`}
                   subtitle={post.status === 'posted' ? `Posted ${timeAgo(post.posted_at ?? null)}` : 'Ready to post'}>
        {post.status === 'approved' && (
          <SheetItem onClick={() => { save(); setSheet(false) }} disabled={mark.isPending}
                     note={`Do this once it's live on ${platform}. You can add the link in the box above.`}>
            Mark as posted
          </SheetItem>
        )}
        {post.status === 'posted' && (
          <SheetItem onClick={() => { undo.mutate(); setSheet(false) }} disabled={undo.isPending}>
            Not posted after all
          </SheetItem>
        )}
        {img && (
          <SheetItem onClick={() => { download(formats[1][0]); setSheet(false) }}>
            Download as {formats[1][1]}
          </SheetItem>
        )}
      </BottomSheet>
    </section>
  )
}
