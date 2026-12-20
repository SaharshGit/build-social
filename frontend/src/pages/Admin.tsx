// Admin only: everyone who has signed in, what their AI use has cost, the demo's total budget, and blocking.
import { useAdminUsers, useBlockUser } from '../api/hooks'
import { ErrorBox, Loading } from '../components/common'
import { rupees } from '../lib/format'

const when = (iso: string | null) =>
  iso ? new Date(iso).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Kolkata' }) : '—'

export default function Admin() {
  const overview = useAdminUsers()
  const block = useBlockUser()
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
        </>
      )}
    </section>
  )
}
