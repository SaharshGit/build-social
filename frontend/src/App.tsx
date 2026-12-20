import { useState } from 'react'
import { Link, Navigate, NavLink, Route, Routes, useLocation } from 'react-router'
import type { Me } from './api/client'
import { useConversations, useHealth, useMe, useSignOut } from './api/hooks'
import { ErrorBox, Loading } from './components/common'
import {
  ClockIcon, CollapseIcon, InboxIcon, LogoMark, PlusIcon, SlidersIcon, TagIcon, UsersIcon,
} from './components/Icons'
import { rupees } from './lib/format'
import Admin from './pages/Admin'
import BrandDetail from './pages/BrandDetail'
import BrandForm from './pages/BrandForm'
import Brands from './pages/Brands'
import Chat from './pages/Chat'
import NewPost from './pages/NewPost'
import NotFound from './pages/NotFound'
import PipelineDetail from './pages/PipelineDetail'
import Pipelines from './pages/Pipelines'
import PostDetail from './pages/PostDetail'
import Login from './pages/Login'
import ReviewQueue from './pages/ReviewQueue'
import Scheduled from './pages/Scheduled'
import ScheduleDetail from './pages/ScheduleDetail'
import ScheduleForm from './pages/ScheduleForm'

const COLLAPSE_KEY = 'buildsocial.sidebar.collapsed'

/** Signed in: the app. Not signed in: the login page. */
export default function App() {
  const me = useMe()
  if (me.isLoading) return <div className="login-page"><Loading what="Loading" /></div>
  if (me.error) return <div className="login-page"><ErrorBox error={me.error} /></div>
  if (!me.data) return <Login />
  return <Shell me={me.data} />
}

function Shell({ me }: { me: Me }) {
  const [collapsed, setCollapsed] = useState(() => {
    try { return localStorage.getItem(COLLAPSE_KEY) === '1' } catch { return false }
  })
  const toggle = () => {
    setCollapsed((c) => {
      try { localStorage.setItem(COLLAPSE_KEY, c ? '0' : '1') } catch { /* private mode: just don't remember */ }
      return !c
    })
  }

  return (
    <div className="layout">
      <aside className={`sidebar${collapsed ? ' collapsed' : ''}`}>
        <div className="sidebar-top">
          <Link to="/" className="logo-mark" title="BuildSocial"><LogoMark /></Link>
          {!collapsed && <span className="logo-word">BuildSocial</span>}
          <button className="collapse-btn" onClick={toggle} title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}>
            <CollapseIcon />
          </button>
        </div>
        <NewChatLink />
        <NavItem to="/pipelines" icon={<SlidersIcon />} label="Pipelines" />
        <NavItem to="/scheduled" icon={<ClockIcon />} label="Scheduled" />
        <NavItem to="/reviews" icon={<InboxIcon />} label="Reviews" />
        <NavItem to="/brands" icon={<TagIcon />} label="Brands" />
        {me.is_admin && <NavItem to="/admin" icon={<UsersIcon />} label="Users" />}
        <Recents />
        <UserBox me={me} />
        <ApiStatus />
      </aside>
      <main className="content">
        <Routes>
          <Route path="/" element={<Chat />} />
          <Route path="/chat/:conversationId" element={<Chat />} />
          <Route path="/pipelines" element={<Pipelines />} />
          <Route path="/pipelines/:runId" element={<PipelineDetail />} />
          <Route path="/runs/:runId" element={<PipelineDetail />} />
          <Route path="/scheduled" element={<Scheduled />} />
          <Route path="/scheduled/new" element={<ScheduleForm />} />
          <Route path="/scheduled/:scheduleId" element={<ScheduleDetail />} />
          <Route path="/scheduled/:scheduleId/edit" element={<ScheduleForm />} />
          <Route path="/reviews" element={<ReviewQueue />} />
          <Route path="/queue" element={<Navigate to="/reviews" replace />} />
          <Route path="/posts/:postId" element={<PostDetail />} />
          <Route path="/new" element={<NewPost />} />
          <Route path="/brands" element={<Brands />} />
          <Route path="/brands/new" element={<BrandForm />} />
          <Route path="/brands/:brandId" element={<BrandDetail />} />
          <Route path="/brands/:brandId/edit" element={<BrandForm />} />
          {me.is_admin && <Route path="/admin" element={<Admin />} />}
          <Route path="*" element={<NotFound />} />
        </Routes>
      </main>
    </div>
  )
}

function NavItem({ to, icon, label }: { to: string; icon: React.ReactNode; label: string }) {
  return (
    <NavLink to={to} className="nav-item" title={label}>
      {icon}
      <span className="nav-label">{label}</span>
    </NavLink>
  )
}

/** "New chat" is highlighted only on the empty new-chat page, not inside an existing chat. */
function NewChatLink() {
  const { pathname } = useLocation()
  return (
    <Link to="/" className={`nav-item${pathname === '/' ? ' active' : ''}`} title="New chat">
      <PlusIcon />
      <span className="nav-label">New chat</span>
    </Link>
  )
}

/** Recent chats, newest activity first. */
function Recents() {
  const conversations = useConversations()
  const list = conversations.data ?? []
  if (list.length === 0) return <div className="recents" />
  return (
    <div className="recents">
      <div className="recents-title">Recents</div>
      {list.map((c) => (
        <NavLink key={c.id} to={`/chat/${c.id}`} title={c.title}>{c.title}</NavLink>
      ))}
    </div>
  )
}

/** Who is signed in, how much of their AI budget is used, and signing out. */
function UserBox({ me }: { me: Me }) {
  const signOut = useSignOut()
  const { used_inr: used, limit_inr: limit } = me.usage
  const share = limit ? Math.min(used / limit, 1) : 0
  return (
    <div className="user-box">
      <div className="user-line" title={me.email}>
        {me.picture
          ? <img className="avatar" src={me.picture} alt="" referrerPolicy="no-referrer" />
          : <span className="avatar">{me.name.slice(0, 1).toUpperCase()}</span>}
        <span className="user-name">{me.name}</span>
        <button className="link-btn small" onClick={() => signOut.mutate()} disabled={signOut.isPending}>
          Sign out
        </button>
      </div>
      <div className="usage" title="What your AI use has cost so far in this demo">
        {limit != null ? (
          <>
            <div className="usage-bar"><span style={{ width: `${share * 100}%` }} className={share > 0.8 ? 'high' : ''} /></div>
            <span>{rupees(used)} of {rupees(limit)} used</span>
          </>
        ) : <span>{rupees(used)} used · no limit</span>}
      </div>
    </div>
  )
}

/** A dot showing whether the API and its database can be reached. */
function ApiStatus() {
  const health = useHealth()
  const state = health.data
  const label = health.isLoading
    ? 'Connecting…'
    : state === 'ok'
      ? 'Connected'
      : state === 'database-down'
        ? 'Database unreachable'
        : 'API unreachable'
  const dot = health.isLoading ? 'dot-wait' : state === 'ok' ? 'dot-ok' : 'dot-bad'
  return (
    <div className="api-status" title={`${label} (checked every 15 seconds)`}>
      <span className={`dot ${dot}`} />
      <span>{label}</span>
    </div>
  )
}
