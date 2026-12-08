import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { onIdTokenChanged, signInWithEmailAndPassword, signOut as fbSignOut } from 'firebase/auth'
import { auth } from '../firebase'
import { setTokenGetter } from '../api/client'
import { AuthContext, type AppUser, type AuthState } from './context'
import { ROLE_LABELS, isRole, type Role } from './roles'

const DEMO_KEY = 'linesight.demoRole'
const demoMode = !auth || import.meta.env.VITE_DEMO_LOGIN === 'true'

function demoUser(role: Role): AppUser {
  return { uid: `demo-${role}`, email: `${role}@demo.linesight`, displayName: `Demo ${ROLE_LABELS[role]}`, role }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AppUser | null>(() => {
    if (!demoMode) return null
    const saved = localStorage.getItem(DEMO_KEY)
    return isRole(saved) ? demoUser(saved) : null
  })
  const [loading, setLoading] = useState(!demoMode)

  useEffect(() => {
    if (demoMode || !auth) {
      setTokenGetter(null)
      return
    }
    const fbAuth = auth
    setTokenGetter(async () => (fbAuth.currentUser ? fbAuth.currentUser.getIdToken() : null))
    // Role comes from a custom claim set by the backend/admin script (issue #12).
    return onIdTokenChanged(fbAuth, async (fbUser) => {
      if (!fbUser) {
        setUser(null)
      } else {
        const token = await fbUser.getIdTokenResult()
        const claim = token.claims.role
        setUser({
          uid: fbUser.uid,
          email: fbUser.email ?? '',
          displayName: fbUser.displayName ?? fbUser.email ?? 'User',
          role: isRole(claim) ? claim : null,
        })
      }
      setLoading(false)
    })
  }, [])

  const value = useMemo<AuthState>(
    () => ({
      user,
      loading,
      demoMode,
      signIn: async (email, password) => {
        if (!auth) throw new Error('Firebase is not configured')
        await signInWithEmailAndPassword(auth, email, password)
      },
      signInDemo: (role) => {
        localStorage.setItem(DEMO_KEY, role)
        setUser(demoUser(role))
      },
      signOut: async () => {
        localStorage.removeItem(DEMO_KEY)
        if (auth && !demoMode) await fbSignOut(auth)
        setUser(null)
      },
    }),
    [user, loading],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
