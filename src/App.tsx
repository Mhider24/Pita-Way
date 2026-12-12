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
  const { user, page, status, enterpriseId, hasOperationalData } = useApp()
  if (status === 'loading') return <div className="min-h-screen bg-muted" aria-busy="true" />
  if (!user) return <SignInView />
  const View = page === 'messages' || page === 'users' || hasOperationalData ? VIEWS[page] : NotConnectedView
  return (
    // Keyed by enterprise: switching drops every cached conversation and reconnects to the new enterprise.
    <ChatProvider key={enterpriseId} enterpriseId={enterpriseId}>
    <SidebarProvider style={{ '--sidebar-width': 'calc(var(--spacing) * 64)', '--header-height': 'calc(var(--spacing) * 14)' } as CSSProperties}>
      <AppSidebar variant="inset" />
      <SidebarInset className="min-w-0">
        <SiteHeader />
        <div className="flex flex-1 flex-col gap-4 p-4 md:gap-6 lg:p-6">
          <View />
        </div>
      </SidebarInset>
    </SidebarProvider>
    </ChatProvider>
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
