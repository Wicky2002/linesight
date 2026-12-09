import type { ReactElement } from 'react'
import { Navigate, Route, Routes } from 'react-router'
import { useAuth } from './auth/useAuth'
import { homeFor } from './nav'
import { AppLayout } from './layout/AppLayout'
import { RequireRole } from './components/RequireRole'
import { Spinner } from './components/ui'
import { LoginPage } from './pages/LoginPage'
import { DashboardPage } from './pages/DashboardPage'
import { TimeStudyPage } from './pages/TimeStudyPage'
import { LinePlanningPage } from './pages/LinePlanningPage'
import { QualityPage } from './pages/QualityPage'
import { MeasurementPage } from './pages/MeasurementPage'
import { WorkflowsPage } from './pages/WorkflowsPage'
import { ApprovalsPage } from './pages/ApprovalsPage'
import { SystemPage } from './pages/SystemPage'
import { ProductionPage } from './pages/ProductionPage'
import { NoRolePage, NotFoundPage } from './pages/MiscPages'

// One entry per screen. Paths and roles live in nav.ts.
const PAGES: Record<string, ReactElement> = {
  '/dashboard': <DashboardPage />,
  '/production': <ProductionPage />,
  '/time-study': <TimeStudyPage />,
  '/line-planning': <LinePlanningPage />,
  '/quality': <QualityPage />,
  '/measurement': <MeasurementPage />,
  '/workflows': <WorkflowsPage />,
  '/approvals': <ApprovalsPage />,
  '/system': <SystemPage />,
}

function Home() {
  const { user } = useAuth()
  return <Navigate to={user ? homeFor(user.role) : '/login'} replace />
}

export default function App() {
  const { loading } = useAuth()
  if (loading) {
    return (
      <div className="login">
        <Spinner label="Loading…" />
      </div>
    )
  }
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route element={<AppLayout />}>
        <Route index element={<Home />} />
        {Object.entries(PAGES).map(([path, element]) => (
          <Route key={path} path={path} element={<RequireRole path={path}>{element}</RequireRole>} />
        ))}
        <Route path="/no-role" element={<NoRolePage />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  )
}
