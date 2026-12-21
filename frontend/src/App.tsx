import { useEffect, useState } from 'react'
import { Link, Navigate, NavLink, Route, Routes, useLocation, useNavigate } from 'react-router'
import type { Me } from './api/client'
import type { ConversationSummary } from './api/client'
import { useConversations, useHealth, useMe, usePosts, useSignOut } from './api/hooks'
import { BottomSheet, SheetItem } from './components/BottomSheet'
import { ErrorBox, Loading } from './components/common'
import {
  BackIcon, ClockIcon, CollapseIcon, ComposeIcon, InboxIcon, LogoMark, MenuIcon, MoreIcon, PlusIcon, SearchIcon,
  SlidersIcon, TagIcon, UsersIcon,
} from './components/Icons'
import { rupees } from './lib/format'
import { PHONE, useMediaQuery } from './lib/useMediaQuery'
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
import { SOURCE_NOTE, SOURCE_URL } from './lib/source'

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
  const phone = useMediaQuery(PHONE)
  const [collapsed, setCollapsed] = useState(() => {
    try { return localStorage.getItem(COLLAPSE_KEY) === '1' } catch { return false }
  })
  const toggle = () => {
    setCollapsed((c) => {
      try { localStorage.setItem(COLLAPSE_KEY, c ? '0' : '1') } catch { /* private mode: just don't remember */ }
      return !c
    })
  }
  // Phones: the sidebar is a drawer behind the ☰ button. It closes on every page change, on Esc, and on a tap outside.
  const [menuOpen, setMenuOpen] = useState(false)
  const [search, setSearch] = useState('')
  const { pathname } = useLocation()
  useEffect(() => { setMenuOpen(false) }, [pathname])
  useEffect(() => { if (!phone) setMenuOpen(false) }, [phone])
  useEffect(() => {
    if (!menuOpen) return
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setMenuOpen(false) }
    window.addEventListener('keydown', onKey)
    document.body.style.overflow = 'hidden' // the page behind the drawer shouldn't scroll
    return () => { window.removeEventListener('keydown', onKey); document.body.style.overflow = '' }
  }, [menuOpen])
  const waiting = usePosts({ status: 'pending' }).data?.length ?? 0
  const narrow = collapsed && !phone // the drawer on a phone is never the narrow icon-only sidebar

  return (
    <div className={`layout${menuOpen ? ' menu-open' : ''}`}>
      <MobileBar onMenu={() => setMenuOpen(true)} />
      <div className="drawer-backdrop" onClick={() => setMenuOpen(false)} />
      <aside className={`sidebar${narrow ? ' collapsed' : ''}`} aria-label="Menu">
        <div className="sidebar-top">
          <Link to="/" className="logo-mark" title="BuildSocial"><LogoMark /></Link>
          {!narrow && <span className="logo-word">BuildSocial</span>}
          <button className="collapse-btn" onClick={toggle} title={narrow ? 'Expand sidebar' : 'Collapse sidebar'}>
            <CollapseIcon />
          </button>
        </div>
        <div className="drawer-top">
          <label className="drawer-search">
            <SearchIcon />
            <input type="search" placeholder="Search chats" value={search} onChange={(e) => setSearch(e.target.value)} />
          </label>
          <Link to="/" className="bar-btn" title="New chat" aria-label="New chat"><ComposeIcon /></Link>
        </div>
        <NewChatLink />
        <NavItem to="/pipelines" icon={<SlidersIcon />} label="Pipelines" />
        <NavItem to="/scheduled" icon={<ClockIcon />} label="Scheduled" />
        <NavItem to="/reviews" icon={<InboxIcon />} label="Reviews" count={waiting} />
        <NavItem to="/brands" icon={<TagIcon />} label="Brands" />
        {me.is_admin && <NavItem to="/admin" icon={<UsersIcon />} label="Users" />}
        <Recents search={search} />
        <UserBox me={me} />
        <ApiStatus />
      </aside>
      <main className={`content${TOP_LEVEL[pathname] ? ' top-level' : ''}`}>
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

// The pages in the menu. On a phone the top bar shows their name, so the page's own heading is hidden (styles.css).
const TOP_LEVEL: Record<string, string> = {
  '/pipelines': 'Pipelines', '/scheduled': 'Scheduled', '/reviews': 'Reviews', '/brands': 'Brands', '/admin': 'Users',
}

/** The top bar's title and where "back" goes when there's no history (the page was opened directly). */
function barFor(pathname: string): { title: string; parent: string } {
  if (TOP_LEVEL[pathname]) return { title: TOP_LEVEL[pathname], parent: '/' }
  const [first, , third] = pathname.split('/').filter(Boolean)
  switch (first) {
    case 'pipelines': case 'runs': return { title: 'Post build', parent: '/pipelines' }
    case 'scheduled':
      if (pathname === '/scheduled/new') return { title: 'New schedule', parent: '/scheduled' }
      return third === 'edit'
        ? { title: 'Edit schedule', parent: pathname.replace(/\/edit$/, '') }
        : { title: 'Schedule', parent: '/scheduled' }
    case 'posts': return { title: 'Post', parent: '/reviews' }
    case 'new': return { title: 'New post', parent: '/' }
    case 'brands':
      if (pathname === '/brands/new') return { title: 'New brand', parent: '/brands' }
      return third === 'edit'
        ? { title: 'Edit brand', parent: pathname.replace(/\/edit$/, '') }
        : { title: 'Brand', parent: '/brands' }
    default: return { title: '', parent: '/' }
  }
}

/** Phones only (hidden on wider screens by styles.css). Chat: ☰ · logo · new chat. Other pages: ‹ back · title. */
function MobileBar({ onMenu }: { onMenu: () => void }) {
  const location = useLocation()
  const navigate = useNavigate()
  const { pathname } = location
  if (pathname === '/' || pathname.startsWith('/chat/')) {
    return (
      <header className="mobile-bar">
        <button className="bar-btn" onClick={onMenu} aria-label="Open menu"><MenuIcon /></button>
        <Link to="/" className="bar-logo"><LogoMark size={20} /><span>BuildSocial</span></Link>
        <Link to="/" className="bar-btn" aria-label="New chat"><ComposeIcon /></Link>
      </header>
    )
  }
  const { title, parent } = barFor(pathname)
  // Go back through the history if this tab has some; if the page was opened directly, go to its parent page.
  const back = () => (location.key !== 'default' ? navigate(-1) : navigate(parent))
  return (
    <header className="mobile-bar">
      <button className="bar-btn" onClick={back} aria-label="Back"><BackIcon /></button>
      <span className="bar-title">{title}</span>
      <span className="bar-btn" aria-hidden="true" />
    </header>
  )
}

function NavItem({ to, icon, label, count }: { to: string; icon: React.ReactNode; label: string; count?: number }) {
  return (
    <NavLink to={to} className="nav-item" title={label}>
      {icon}
      <span className="nav-label">{label}</span>
      {!!count && <span className="nav-count">{count}</span>}
    </NavLink>
  )
}

/** "New chat" is highlighted only on the empty new-chat page, not inside an existing chat. */
function NewChatLink() {
  const { pathname } = useLocation()
  return (
    <Link to="/" className={`nav-item new-chat${pathname === '/' ? ' active' : ''}`} title="New chat">
      <PlusIcon />
      <span className="nav-label">New chat</span>
    </Link>
  )
}

/** Which day group a chat goes in, by when it last changed. */
function dayGroup(updatedAt: string): string {
  const startOfToday = new Date()
  startOfToday.setHours(0, 0, 0, 0)
  const t = new Date(updatedAt).getTime()
  if (t >= startOfToday.getTime()) return 'Today'
  if (t >= startOfToday.getTime() - 86_400_000) return 'Yesterday'
  return 'Earlier'
}

/** Recent chats, newest activity first. On phones they're grouped by day (the group names are hidden on desktop). */
function Recents({ search }: { search: string }) {
  const conversations = useConversations()
  const q = search.trim().toLowerCase()
  const list = (conversations.data ?? []).filter((c) => !q || c.title.toLowerCase().includes(q))
  if (list.length === 0) {
    return <div className="recents">{q && <div className="recents-empty">No chats match.</div>}</div>
  }
  const groups: [string, ConversationSummary[]][] = []
  for (const c of list) {
    const day = dayGroup(c.updated_at)
    if (groups.at(-1)?.[0] !== day) groups.push([day, []])
    groups.at(-1)![1].push(c)
  }
  return (
    <div className="recents">
      <div className="recents-title">Recents</div>
      {groups.map(([day, chats]) => (
        <div key={day} className="recents-group">
          <div className="recents-day">{day}</div>
          {chats.map((c) => (
            <NavLink key={c.id} to={`/chat/${c.id}`} title={c.title}>{c.title}</NavLink>
          ))}
        </div>
      ))}
    </div>
  )
}

/** Who is signed in, how much of their AI budget is used, and signing out. */
function UserBox({ me }: { me: Me }) {
  const signOut = useSignOut()
  const [sheet, setSheet] = useState(false)
  const { used_inr: used, limit_inr: limit } = me.usage
  const share = limit ? Math.min(used / limit, 1) : 0
  return (
    <div className="user-box">
      <div className="user-line" title={me.email}>
        {me.picture
          ? <img className="avatar" src={me.picture} alt="" referrerPolicy="no-referrer" />
          : <span className="avatar">{me.name.slice(0, 1).toUpperCase()}</span>}
        <span className="user-name">{me.name}</span>
        <button className="link-btn small desktop-only" onClick={() => signOut.mutate()} disabled={signOut.isPending}>
          Sign out
        </button>
        <button className="bar-btn phone-only" onClick={() => setSheet(true)} aria-label="Account"><MoreIcon /></button>
      </div>
      <div className="usage" title="What your AI use has cost so far in this demo">
        {limit != null ? (
          <>
            <div className="usage-bar"><span style={{ width: `${share * 100}%` }} className={share > 0.8 ? 'high' : ''} /></div>
            <span>{rupees(used)} of {rupees(limit)} used</span>
          </>
        ) : <span>{rupees(used)} used · no limit</span>}
      </div>
      <BottomSheet open={sheet} onClose={() => setSheet(false)} title={me.name} subtitle={me.email}>
        <a className="sheet-item" href={SOURCE_URL} target="_blank" rel="noreferrer">
          <span className="sheet-item-label">Source code</span>
          <span className="sheet-item-note">{SOURCE_NOTE}</span>
        </a>
        <SheetItem onClick={() => signOut.mutate()} disabled={signOut.isPending}>Sign out</SheetItem>
      </BottomSheet>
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
    <div className="api-status">
      <span className={`dot ${dot}`} title={`${label} (checked every 15 seconds)`} />
      <span title={`${label} (checked every 15 seconds)`}>{label}</span>
      <a className="source-link" href={SOURCE_URL} target="_blank" rel="noreferrer" title={SOURCE_NOTE}>Source code</a>
    </div>
  )
}
