// Admin only: everyone who has signed in, and what their AI use has cost so far.
import { useAdminUsers } from '../api/hooks'
import { ErrorBox, Loading } from '../components/common'
import { rupees } from '../lib/format'

const when = (iso: string | null) =>
  iso ? new Date(iso).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Kolkata' }) : '—'

export default function Admin() {
  const users = useAdminUsers()
  const total = (users.data ?? []).reduce((sum, u) => sum + u.used_inr, 0)
  return (
    <section className="page">
      <h1>Users</h1>
      <p className="subtitle">Everyone who has signed in. Total AI cost so far: {rupees(total)}.</p>
      {users.isLoading && <Loading what="Loading users" />}
      {users.error && <ErrorBox error={users.error} />}
      {users.data && (
        <div className="card">
          <table className="admin-table">
            <thead>
              <tr><th>Name</th><th>Email</th><th>Used</th><th>First sign-in</th><th>Last sign-in</th></tr>
            </thead>
            <tbody>
              {users.data.map((u) => (
                <tr key={u.email}>
                  <td>{u.name}{u.is_admin && <span className="badge badge-muted" style={{ marginLeft: 6 }}>admin</span>}</td>
                  <td>{u.email}</td>
                  <td>{rupees(u.used_inr)}{u.limit_inr != null && <span className="muted"> of {rupees(u.limit_inr)}</span>}</td>
                  <td>{when(u.created_at)}</td>
                  <td>{when(u.last_login_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
