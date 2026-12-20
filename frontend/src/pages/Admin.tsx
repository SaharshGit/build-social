// Admin only: everyone who has signed in, what their AI use has cost, the demo's total budget, and blocking.
import { useState } from 'react'
import type { AdminUser } from '../api/client'
import { useAdminUsers, useBlockUser } from '../api/hooks'
import { BottomSheet, SheetItem } from '../components/BottomSheet'
import { ErrorBox, Loading } from '../components/common'
import { MoreIcon } from '../components/Icons'
import { rupees, timeAgo } from '../lib/format'
import { PHONE, useMediaQuery } from '../lib/useMediaQuery'

const when = (iso: string | null) =>
  iso ? new Date(iso).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Kolkata' }) : '—'

export default function Admin() {
  const overview = useAdminUsers()
  const block = useBlockUser()
  const phone = useMediaQuery(PHONE)
  const [picked, setPicked] = useState<AdminUser | null>(null)
  const data = overview.data
  const share = data ? Math.min(data.total_used_inr / data.total_limit_inr, 1) : 0
  return (
    <section className="page">
      <h1>Users</h1>
      <p className="subtitle">Everyone who has signed in, and what their AI use has cost. Your own use isn't counted.</p>
      {overview.isLoading && <Loading what="Loading users" />}
      {overview.error && <ErrorBox error={overview.error} />}
      {data && (
        <>
          <div className="card budget-card">
            <strong>Demo budget: {rupees(data.total_used_inr)} of {rupees(data.total_limit_inr)} used</strong>
            <div className="usage-bar"><span style={{ width: `${share * 100}%` }} className={share > 0.8 ? 'high' : ''} /></div>
            <span className="muted small">
              When it's used up, new AI work stops for everyone except admins. Change it with BUILDSOCIAL_TOTAL_LIMIT_INR.
            </span>
          </div>
          {block.error && <ErrorBox error={block.error} />}
          {phone ? (
            <>
              <div className="list-label">{data.users.length} {data.users.length === 1 ? 'person' : 'people'}</div>
              <div className="user-list">
                {data.users.map((u) => <UserRow key={u.id} user={u} onMore={() => setPicked(u)} />)}
              </div>
              <BottomSheet open={!!picked} onClose={() => setPicked(null)} title={picked?.name}
                           subtitle={picked ? `${picked.email} · signed in ${timeAgo(picked.last_login_at)}` : ''}>
                {picked && (
                  <SheetItem danger={!picked.blocked} disabled={block.isPending}
                             note={picked.blocked ? 'They can sign in again.' : "They're signed out at once and can't use the demo until you unblock them. Their data stays."}
                             onClick={() => { block.mutate({ id: picked.id, blocked: !picked.blocked }); setPicked(null) }}>
                    {picked.blocked ? 'Unblock' : 'Block'}
                  </SheetItem>
                )}
              </BottomSheet>
            </>
          ) : (
          <div className="card">
            <table className="admin-table">
              <thead>
                <tr><th>Name</th><th>Email</th><th>Used</th><th>First sign-in</th><th>Last sign-in</th><th /></tr>
              </thead>
              <tbody>
                {data.users.map((u) => (
                  <tr key={u.id} className={u.blocked ? 'blocked' : ''}>
                    <td>
                      {u.name}
                      {u.is_admin && <span className="badge badge-muted" style={{ marginLeft: 6 }}>admin</span>}
                      {u.blocked && <span className="badge badge-bad" style={{ marginLeft: 6 }}>blocked</span>}
                    </td>
                    <td>{u.email}</td>
                    <td>{rupees(u.used_inr)}{u.limit_inr != null && <span className="muted"> of {rupees(u.limit_inr)}</span>}</td>
                    <td>{when(u.created_at)}</td>
                    <td>{when(u.last_login_at)}</td>
                    <td>
                      {!u.is_admin && (
                        <button className="link-btn" disabled={block.isPending}
                                onClick={() => {
                                  if (u.blocked || confirm(`Block ${u.email}? They're signed out at once; their data stays.`))
                                    block.mutate({ id: u.id, blocked: !u.blocked })
                                }}>
                          {u.blocked ? 'Unblock' : 'Block'}
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          )}
        </>
      )}
    </section>
  )
}

/** Phones: one person as a list row (avatar, name, email, spend bar, amount, ⋯). */
function UserRow({ user: u, onMore }: { user: AdminUser; onMore: () => void }) {
  const share = u.limit_inr ? Math.min(u.used_inr / u.limit_inr, 1) : 0
  return (
    <div className={`user-row${u.blocked ? ' blocked' : ''}`}>
      <span className="avatar">{u.name.slice(0, 1).toUpperCase()}</span>
      <div className="user-row-info">
        <div className="user-row-name">{u.name}{u.is_admin && <span className="badge badge-muted">admin</span>}</div>
        <div className="muted small user-row-email">{u.email}</div>
        {u.limit_inr != null && (
          <div className="usage-bar"><span style={{ width: `${share * 100}%` }} className={share > 0.8 ? 'high' : ''} /></div>
        )}
      </div>
      <span className={`user-row-amount${u.blocked || share > 0.8 ? ' bad' : ''}`}>
        {u.blocked ? 'Blocked' : rupees(u.used_inr)}
      </span>
      {u.is_admin ? <span className="bar-btn" /> : (
        <button className="bar-btn" onClick={onMore} aria-label={`Actions for ${u.name}`}><MoreIcon /></button>
      )}
    </div>
  )
}
