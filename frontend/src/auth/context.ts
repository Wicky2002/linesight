import { createContext } from 'react'
import type { Role } from './roles'

export type AppUser = {
  uid: string
  email: string
  displayName: string
  /** null when a Firebase account exists but no role claim has been set yet */
  role: Role | null
}

export type AuthState = {
  user: AppUser | null
  loading: boolean
  /** true when there is no Firebase config (or VITE_DEMO_LOGIN=true): pick a role, no password */
  demoMode: boolean
  /** true when the Firebase web config is present (demo mode can still be forced with VITE_DEMO_LOGIN) */
  firebaseConfigured: boolean
  signIn: (email: string, password: string) => Promise<void>
  signInDemo: (role: Role) => void
  signOut: () => Promise<void>
}

export const AuthContext = createContext<AuthState | null>(null)
