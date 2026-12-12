import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { XIcon } from 'lucide-react'
import { api, apiUser } from '@/lib/api'
import { ROLE_LABEL } from '@/data/permissions'
import type { Role } from '@/data/types'
import { useApp } from '@/state'

export interface ChatMember { id: string; name: string; role: Role; online: boolean; lastReadMessageId: number }
export interface ChatConversation {
  id: number
  kind: 'direct' | 'group'
  title: string | null
  name: string
  createdBy: string
  lastMessageAt: string
  unread: number
  isMember: boolean
  members: ChatMember[]
  lastMessage: { id: number; senderId: string; senderName: string; createdAt: string; deleted: boolean; body: string | null } | null
}
export interface ChatMessage {
  id: number
  senderId: string
  senderName: string
  body: string | null
  createdAt: string
  editedAt: string | null
  deleted: boolean
  replyTo: { id: number; senderName: string; deleted: boolean; body: string | null } | null
}
export interface Contact { id: string; name: string; role: Role; online: boolean; locations: string[] }
export interface ChatNotification {
  id: number
  kind: 'message' | 'added_to_group'
  conversationId: number
  createdAt: string
  read: boolean
  actorName: string
  actorRole: Role
  conversationName: string
  preview: string | null
}
export type ChatEvent =
  | { type: 'message'; conversationId: number; messageId: number; senderId: string; senderName: string; senderRole: Role; conversationName: string; preview: string }
  | { type: 'message_updated' | 'conversation'; conversationId: number }
  | { type: 'read'; conversationId: number; userId: string }
  | { type: 'added_to_group'; conversationId: number; actorName: string; title: string }

interface Toast { key: number; title: string; body: string; conversationId: number }

const MANAGER_ROLES: Role[] = ['store_manager', 'district_manager']

function useChatStore(enterpriseId: string) {
  const { user, page, setPage } = useApp()
  const [conversations, setConversations] = useState<ChatConversation[]>([])
  const [notifications, setNotifications] = useState<{ unread: number; items: ChatNotification[] }>({ unread: 0, items: [] })
  const [connected, setConnected] = useState(false)
  const [toasts, setToasts] = useState<Toast[]>([])
  const [requestedConversation, setRequestedConversation] = useState<number | null>(null)
  const listeners = useRef(new Set<(event: ChatEvent) => void>())
  const activeConversation = useRef<number | null>(null)
  const pageRef = useRef(page)
  pageRef.current = page

  const refresh = useCallback(async () => {
    try {
      const [list, notes] = await Promise.all([
        api<ChatConversation[]>('/api/chat/conversations'),
        api<{ unread: number; items: ChatNotification[] }>('/api/chat/notifications'),
      ])
      setConversations(list)
      setNotifications(notes)
    } catch { /* shown as offline by the connection state */ }
  }, [])

  const toast = useCallback((t: Omit<Toast, 'key'>) => {
    const key = Date.now() + Math.random()
    setToasts((all) => [...all.slice(-2), { ...t, key }])
    window.setTimeout(() => setToasts((all) => all.filter((x) => x.key !== key)), 6000)
  }, [])

  useEffect(() => {
    void refresh()
    const source = new EventSource(`/api/chat/events?enterprise=${encodeURIComponent(enterpriseId)}&user=${encodeURIComponent(apiUser() ?? '')}`)
    source.onopen = () => {
      setConnected(true)
      void refresh() // catch up on anything missed while disconnected
    }
    source.onerror = () => setConnected(false)
    source.onmessage = (e) => {
      let event: ChatEvent
      try { event = JSON.parse(e.data) } catch { return }
      void refresh()
      listeners.current.forEach((listener) => listener(event))
      const viewing = pageRef.current === 'messages' && activeConversation.current === event.conversationId && document.visibilityState === 'visible'
      if (event.type === 'message' && event.senderId !== user?.id && !viewing) {
        const fromManager = MANAGER_ROLES.includes(event.senderRole)
        toast({
          title: fromManager ? `${event.senderName} (${ROLE_LABEL[event.senderRole]})` : event.senderName,
          body: event.conversationName !== event.senderName ? `${event.conversationName}: ${event.preview}` : event.preview,
          conversationId: event.conversationId,
        })
      }
      if (event.type === 'added_to_group') {
        toast({ title: `Added to ${event.title}`, body: `${event.actorName} added you to the group.`, conversationId: event.conversationId })
      }
    }
    // Keeps online status and counts fresh even when nothing is happening.
    const timer = window.setInterval(() => void refresh(), 30000)
    return () => {
      source.close()
      window.clearInterval(timer)
    }
  }, [enterpriseId, refresh, toast, user?.id])

  const subscribe = useCallback((listener: (event: ChatEvent) => void) => {
    listeners.current.add(listener)
    return () => { listeners.current.delete(listener) }
  }, [])

  const openConversation = (id: number) => {
    setRequestedConversation(id)
    setPage('messages')
  }

  const markNotificationsRead = async () => {
    try {
      await api('/api/chat/notifications/read', { method: 'POST', body: {} })
      await refresh()
    } catch { /* retried on the next refresh */ }
  }

  const unreadTotal = useMemo(() => conversations.reduce((sum, c) => sum + c.unread, 0), [conversations])

  return {
    enterpriseId, conversations, setConversations, refresh, unreadTotal, notifications, markNotificationsRead, connected,
    subscribe, openConversation, requestedConversation, clearRequestedConversation: () => setRequestedConversation(null),
    setActiveConversation: (id: number | null) => { activeConversation.current = id },
    toasts, dismissToast: (key: number) => setToasts((all) => all.filter((t) => t.key !== key)),
  }
}

type ChatStore = ReturnType<typeof useChatStore>
const ChatContext = createContext<ChatStore | null>(null)

/** Messaging state for one enterprise. Keyed by enterprise, so switching starts clean. */
export function ChatProvider({ enterpriseId, children }: { enterpriseId: string; children: ReactNode }) {
  const store = useChatStore(enterpriseId)
  return (
    <ChatContext.Provider value={store}>
      {children}
      <div className="pointer-events-none fixed right-4 bottom-4 z-50 grid w-80 max-w-[calc(100vw-2rem)] gap-2" aria-live="polite">
        {store.toasts.map((t) => (
          <div key={t.key} className="pointer-events-auto flex items-start gap-2 rounded-lg border bg-popover p-3 text-sm text-popover-foreground shadow-md">
            <button type="button" className="grid min-w-0 flex-1 gap-0.5 text-left" onClick={() => { store.openConversation(t.conversationId); store.dismissToast(t.key) }}>
              <span className="truncate font-medium">{t.title}</span>
              <span className="line-clamp-2 text-muted-foreground">{t.body}</span>
            </button>
            <button type="button" aria-label="Dismiss" className="text-muted-foreground hover:text-foreground" onClick={() => store.dismissToast(t.key)}>
              <XIcon className="size-4" />
            </button>
          </div>
        ))}
      </div>
    </ChatContext.Provider>
  )
}

export function useChat() {
  const ctx = useContext(ChatContext)
  if (!ctx) throw new Error('useChat must be used inside ChatProvider')
  return ctx
}

export const initials = (name: string) => name.split(/\s+/).filter(Boolean).slice(0, 2).map((p) => p[0]!.toUpperCase()).join('')
