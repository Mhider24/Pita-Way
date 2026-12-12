import { BellIcon } from 'lucide-react'
import { CLARKSTON_LOCATION_ID } from '@/data/forecast-api'
import { useApp, type Page } from '@/state'
import { useChat } from '@/chat'
import { DATES, dayLabel } from '@/data/calendar'
import { ROLE_LABEL } from '@/data/permissions'
import { pageTitle } from '@/components/app-sidebar'
import { Button } from '@/components/ui/button'
import { DropdownMenu, DropdownMenuContent, DropdownMenuGroup, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Separator } from '@/components/ui/separator'
import { SidebarTrigger } from '@/components/ui/sidebar'
import { cn } from '@/lib/utils'

/** Pages that don't depend on the selected location and date. */
const UNSCOPED: Page[] = ['users', 'messages']
const DAY_ITEMS = DATES.map((d) => ({ label: dayLabel(d), value: d }))

export function SiteHeader() {
  const { page, myLocations, locationId, setLocationId, date, setDate, allowed, enterprises, enterpriseId, setEnterpriseId, hasOperationalData } = useApp()
  const isConnectedDate = locationId === CLARKSTON_LOCATION_ID
    && (page === 'forecast' || (page === 'schedule' && allowed('forecast.view')))
  const locations = myLocations.map((l) => ({ label: `${l.name} #${l.storeNumber}`, value: l.id }))
  const enterpriseItems = enterprises.map((e) => ({ label: e.name, value: e.id }))

  return (
    <header className="flex h-(--header-height) shrink-0 items-center gap-2 border-b">
      <div className="flex w-full flex-wrap items-center gap-1 px-4 lg:gap-2 lg:px-6">
        <SidebarTrigger className="-ml-1" />
        <Separator orientation="vertical" className="mx-2 h-4 data-vertical:self-auto" />
        <h1 className="text-base font-medium">{pageTitle(page)}</h1>
        <div className="ml-auto flex items-center gap-2">
          {/* Only accounts assigned to more than one enterprise can switch. */}
          {enterpriseItems.length > 1 && (
            <Select items={enterpriseItems} value={enterpriseId} onValueChange={(v) => v && setEnterpriseId(v)}>
              <SelectTrigger size="sm" className="w-44" aria-label="Enterprise"><SelectValue /></SelectTrigger>
              <SelectContent align="end">
                {enterpriseItems.map((e) => <SelectItem key={e.value} value={e.value}>{e.label}</SelectItem>)}
              </SelectContent>
            </Select>
          )}
          {!UNSCOPED.includes(page) && hasOperationalData && (
            <>
              <Select items={locations} value={locationId} onValueChange={(v) => v && setLocationId(v)} disabled={locations.length < 2}>
                <SelectTrigger size="sm" className="w-44" aria-label="Location"><SelectValue /></SelectTrigger>
                <SelectContent align="end">
                  {locations.map((l) => <SelectItem key={l.value} value={l.value}>{l.label}</SelectItem>)}
                </SelectContent>
              </Select>
              {!isConnectedDate && <Select items={DAY_ITEMS} value={date} onValueChange={(v) => v && setDate(v)}>
                <SelectTrigger size="sm" className="w-40" aria-label="Date"><SelectValue /></SelectTrigger>
                <SelectContent align="end">
                  {DAY_ITEMS.map((d) => <SelectItem key={d.value} value={d.value}>{d.label}</SelectItem>)}
                </SelectContent>
              </Select>}
            </>
          )}
          {allowed('messages.use') && <NotificationsMenu />}
        </div>
      </div>
    </header>
  )
}

function NotificationsMenu() {
  const { notifications, openConversation, markNotificationsRead } = useChat()
  const { unread, items } = notifications
  return (
    <DropdownMenu>
      <DropdownMenuTrigger render={<Button variant="ghost" size="icon" className="relative" aria-label={unread ? `Notifications, ${unread} unread` : 'Notifications'} />}>
        <BellIcon />
        {unread > 0 && (
          <span className="absolute top-1 right-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-primary px-1 text-[10px] font-semibold text-primary-foreground">
            {unread > 99 ? '99+' : unread}
          </span>
        )}
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-80">
        <DropdownMenuGroup>
          <DropdownMenuLabel>Notifications</DropdownMenuLabel>
        </DropdownMenuGroup>
        <DropdownMenuSeparator />
        {items.length === 0 && <p className="px-2 py-4 text-center text-sm text-muted-foreground">You're all caught up.</p>}
        {items.slice(0, 8).map((item) => (
          <DropdownMenuItem key={item.id} onClick={() => openConversation(item.conversationId)} className="items-start">
            <span className={cn('mt-1.5 size-2 shrink-0 rounded-full', item.read ? 'bg-transparent' : 'bg-primary')} aria-hidden />
            <span className="grid min-w-0 gap-0.5">
              <span className="truncate text-sm">
                {item.kind === 'added_to_group'
                  ? <><span className="font-medium">{item.actorName}</span> added you to {item.conversationName}</>
                  : <><span className="font-medium">{item.actorName}</span>{item.actorRole === 'store_manager' || item.actorRole === 'district_manager' ? ` (${ROLE_LABEL[item.actorRole]})` : ''}{item.conversationName !== item.actorName ? ` in ${item.conversationName}` : ''}</>}
              </span>
              {item.preview && <span className="truncate text-xs text-muted-foreground">{item.preview}</span>}
            </span>
          </DropdownMenuItem>
        ))}
        {unread > 0 && (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuItem onClick={() => void markNotificationsRead()}>Mark all as read</DropdownMenuItem>
          </>
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
