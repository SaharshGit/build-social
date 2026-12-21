// The login page: Google's own "Sign in with Google" button. Google signs the person in and hands this page an
// ID token; we send it to the API, which checks it and answers with our session cookie (see routes/auth.py).
import { useEffect, useRef, useState } from 'react'
import { useAuthConfig, useGoogleSignIn } from '../api/hooks'
import { ErrorBox, Loading } from '../components/common'
import { LogoMark } from '../components/Icons'
import { SOURCE_NOTE, SOURCE_URL } from '../lib/source'

// The bits of Google Identity Services (accounts.google.com/gsi/client) this page uses.
type GoogleId = {
  initialize: (options: { client_id: string; callback: (r: { credential: string }) => void }) => void
  renderButton: (parent: HTMLElement, options: Record<string, string | number>) => void
}
declare global {
  interface Window { google?: { accounts: { id: GoogleId } } }
}

const GSI_SRC = 'https://accounts.google.com/gsi/client'

/** Loads Google's sign-in script once. */
function loadGoogle(): Promise<GoogleId> {
  if (window.google) return Promise.resolve(window.google.accounts.id)
  return new Promise((resolve, reject) => {
    let script = document.querySelector<HTMLScriptElement>(`script[src="${GSI_SRC}"]`)
    if (!script) {
      script = document.createElement('script')
      script.src = GSI_SRC
      script.async = true
      document.head.appendChild(script)
    }
    script.addEventListener('load', () => resolve(window.google!.accounts.id))
    script.addEventListener('error', () => reject(new Error("Couldn't load Google sign-in.")))
  })
}

export default function Login() {
  const config = useAuthConfig()
  const signIn = useGoogleSignIn()
  const button = useRef<HTMLDivElement>(null)
  const [scriptError, setScriptError] = useState<string | null>(null)
  const clientId = config.data?.google_client_id
  const { mutate } = signIn

  useEffect(() => {
    if (!clientId) return
    let cancelled = false
    loadGoogle().then((id) => {
      if (cancelled || !button.current) return
      id.initialize({ client_id: clientId, callback: (r) => mutate(r.credential) })
      id.renderButton(button.current, { theme: 'outline', size: 'large', shape: 'pill', text: 'signin_with', width: 280 })
    }).catch((e: Error) => setScriptError(e.message))
    return () => { cancelled = true }
  }, [clientId, mutate])

  return (
    <div className="login-page">
      <div className="login-card">
        <div className="login-logo"><LogoMark /><span className="logo-word">BuildSocial</span></div>
        <h1>Sign in</h1>
        <p className="muted">
          A demo of BuildSocial, the AI social media assistant. Sign in with your Google account to try it.
        </p>
        {config.isLoading && <Loading what="Loading" />}
        {config.error && <ErrorBox error={config.error} />}
        {config.data && !clientId && <p className="warn small">Sign-in isn't set up yet (GOOGLE_CLIENT_ID is empty).</p>}
        <div ref={button} className="login-button" />
        {signIn.isPending && <p className="muted small">Signing in…</p>}
        {signIn.error && <ErrorBox error={signIn.error} />}
        {scriptError && <p className="warn small">{scriptError}</p>}
        <p className="muted small login-note">
          Each person gets their own workspace, with an example brand to try, and up to ₹10 of AI use.
        </p>
        <p className="muted small login-source">
          {SOURCE_NOTE}: <a href={SOURCE_URL} target="_blank" rel="noreferrer">source code</a>
        </p>
      </div>
    </div>
  )
}
