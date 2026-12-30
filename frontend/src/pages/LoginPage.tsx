import { useTr } from '../i18n'
import { useState, type FormEvent } from 'react'
import { Navigate, useLocation } from 'react-router'
import { useAuth } from '../auth/useAuth'
import { DEMO_USERS, ROLES, ROLE_LABELS, demoLoginTitle } from '../auth/roles'
import { canOpen, homeFor } from '../nav'
import { LanguageSwitch } from '../layout/LanguageSwitch'
import { ErrorNote } from '../components/ui'
import { Logo } from '../components/icons'

export function LoginPage() {
  const tr = useTr()
  const { user, demoMode, firebaseConfigured, signIn, signInDemo } = useAuth()
  const location = useLocation()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  if (user) {
    const from = (location.state as { from?: string } | null)?.from
    return <Navigate to={from && canOpen(user.role, from) ? from : homeFor(user.role)} replace />
  }

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await signIn(email, password)
    } catch (err) {
      const code = (err as { code?: string }).code ?? ''
      setError(code.includes('invalid') || code.includes('wrong') ? tr('Wrong email or password.') : tr('Could not sign in. Try again.'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="login">
      <div className="login-card card">
        <div className="brand brand-lg">
          <Logo size={30} />
          LineSight
        </div>
        <LanguageSwitch />
        <p className="muted">{tr('AI helper for garment factories')}</p>

        {demoMode ? (
          <>
            <p className="small">{tr('{x}. Pick a role:', { x: tr(demoLoginTitle(firebaseConfigured)) })}</p>
            <p className="muted small">{tr('Signs in as the seed user for that role. Run the backend with AUTH_MODE=dev to use real data.')}</p>
            <div className="role-grid">
              {ROLES.map((r) => (
                <button key={r} className="btn role-btn" onClick={() => signInDemo(r)}>
                  <span>{tr(ROLE_LABELS[r])}</span>
                  <span className="role-name">{DEMO_USERS[r].name}</span>
                </button>
              ))}
            </div>
          </>
        ) : (
          <form onSubmit={submit} className="form">
            <label>
              <span className="field-label">{tr('Email')}</span>
              <input type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required />
            </label>
            <label>
              <span className="field-label">{tr('Password')}</span>
              <input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
            </label>
            <ErrorNote error={error} />
            <button className="btn btn-primary" disabled={busy}>
              {busy ? tr('Signing in…') : tr('Sign in')}
            </button>
          </form>
        )}
      </div>
    </div>
  )
}
