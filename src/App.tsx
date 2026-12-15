import type { CSSProperties } from 'react'
import { AppProvider, useApp, type Page } from './state'
import { AppSidebar } from './components/app-sidebar'
import { SiteHeader } from './components/site-header'
import { SidebarInset, SidebarProvider } from './components/ui/sidebar'
import { TooltipProvider } from './components/ui/tooltip'
import { SignInView } from './views/sign-in'
import { DashboardView } from './views/dashboard'
import { ForecastView } from './views/forecast'
import { ScheduleView } from './views/schedule'
import { SplhView } from './views/splh'
import { OverridesView } from './views/overrides'
import { AlertsView } from './views/alerts'
import { DataView } from './views/data'
import { UsersView } from './views/users'
import { MessagesView } from './views/messages'
import { ChatProvider } from './chat'
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from './components/ui/empty'
import { StoreIcon } from 'lucide-react'

const VIEWS: Record<Page, () => React.JSX.Element> = {
  dashboard: DashboardView,
  forecast: ForecastView,
  schedule: ScheduleView,
  splh: SplhView,
  overrides: OverridesView,
  alerts: AlertsView,
  data: DataView,
  users: UsersView,
  messages: MessagesView,
}

/** Forecasting, scheduling and labor need operational data, which only Pita Way's stores have so far. */
function NotConnectedView() {
  const { enterprise } = useApp()
  return (
    <Empty className="border">
      <EmptyHeader>
        <EmptyMedia variant="icon"><StoreIcon /></EmptyMedia>
        <EmptyTitle>No store data for {enterprise?.name ?? 'this enterprise'} yet</EmptyTitle>
        <EmptyDescription>Forecasts, schedules and labor reports appear here once this enterprise's sales and scheduling systems are connected. Messages already work.</EmptyDescription>
      </EmptyHeader>
    </Empty>
  )
}

function Shell() {
  const { user, page, status, enterpriseId, locationId, allowed, hasOperationalData, sessionNotice, dismissSessionNotice } = useApp()
  if (status === 'loading') return <div className="min-h-screen bg-muted" aria-busy="true" />
  if (!user) return <>{sessionNotice && <SessionNotice text={sessionNotice} onDismiss={dismissSessionNotice} />}<SignInView /></>
  const View = page === 'messages' || page === 'users' || hasOperationalData ? VIEWS[page] : NotConnectedView
  return (
    // Keyed by account and enterprise: switching either drops cached conversations and reconnects.
    <ChatProvider key={`${user.id}:${enterpriseId}`} enterpriseId={enterpriseId}>
    <SidebarProvider style={{ '--sidebar-width': 'calc(var(--spacing) * 64)', '--header-height': 'calc(var(--spacing) * 14)' } as CSSProperties}>
      <AppSidebar variant="inset" />
      <SidebarInset className="min-w-0">
        <SiteHeader />
        {sessionNotice && <SessionNotice text={sessionNotice} onDismiss={dismissSessionNotice} />}
        <div className="flex flex-1 flex-col gap-4 p-4 md:gap-6 lg:p-6">
          {page !== 'messages' && !(locationId === 'pw-101' && allowed('forecast.view') && (page === 'forecast' || page === 'schedule')) && (
            <div role="note" className="rounded-lg border bg-muted p-3 text-sm">
              Sample workspace · This page uses simulated records. For model results, choose Clarkston in Forecast or Schedule as a manager.
            </div>
          )}
          <View />
        </div>
      </SidebarInset>
    </SidebarProvider>
    </ChatProvider>
  )
}

function SessionNotice({ text, onDismiss }: { text: string; onDismiss: () => void }) {
  return (
    <div role="status" className="flex items-center gap-3 border-b bg-muted px-4 py-2 text-sm lg:px-6">
      <span className="flex-1">{text}</span>
      <button type="button" className="font-medium underline-offset-4 hover:underline" onClick={onDismiss}>Dismiss</button>
    </div>
  )
}

export default function App() {
  return (
    <AppProvider>
      <TooltipProvider>
        <Shell />
      </TooltipProvider>
    </AppProvider>
  )
}
