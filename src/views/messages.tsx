import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import {
  ArrowLeftIcon, CornerUpLeftIcon, EyeIcon, MessageSquareIcon, MoreHorizontalIcon, PencilIcon, PlusIcon, SearchIcon,
  SendIcon, ShieldIcon, Trash2Icon, UsersIcon, XIcon,
} from 'lucide-react'
import { useApp } from '@/state'
import { useChat, initials, type ChatConversation, type ChatMessage, type Contact } from '@/chat'
import { api, ApiError } from '@/lib/api'
import { ROLE_LABEL } from '@/data/permissions'
import { Avatar, AvatarBadge, AvatarFallback } from '@/components/ui/avatar'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty'
import { Input } from '@/components/ui/input'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Textarea } from '@/components/ui/textarea'
import { cn } from '@/lib/utils'

const GROUP_CREATORS = ['store_manager', 'district_manager', 'admin']
const errorText = (e: unknown) => (e instanceof Error ? e.message : 'Something went wrong. Try again.')

const sameDay = (a: Date, b: Date) => a.toDateString() === b.toDateString()
function shortTime(iso: string) {
  const d = new Date(iso)
  return sameDay(d, new Date())
    ? d.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' })
    : d.toLocaleDateString('en-US', { month: 'short', day: 'numeric' })
}
const fullTime = (iso: string) => new Date(iso).toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })

export function MessagesView() {
  const { user } = useApp()
  const chat = useChat()
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [mode, setMode] = useState<'mine' | 'moderation'>('mine')
  const [search, setSearch] = useState('')
  const [contacts, setContacts] = useState<Contact[]>([])
  const [adminList, setAdminList] = useState<ChatConversation[]>([])
  const [newGroup, setNewGroup] = useState(false)
  const [error, setError] = useState('')
  const isAdmin = user!.role === 'admin'
  const canCreateGroups = GROUP_CREATORS.includes(user!.role)

  useEffect(() => {
    api<Contact[]>('/api/chat/directory').then(setContacts).catch((e) => setError(errorText(e)))
  }, [chat.enterpriseId])

  useEffect(() => {
    if (mode !== 'moderation') return
    api<ChatConversation[]>('/api/chat/admin/conversations').then(setAdminList).catch((e) => setError(errorText(e)))
  }, [mode, chat.conversations])

  // Opened from a notification or toast.
  useEffect(() => {
    if (chat.requestedConversation === null) return
    setMode('mine')
    setSelectedId(chat.requestedConversation)
    chat.clearRequestedConversation()
  }, [chat.requestedConversation, chat])

  useEffect(() => {
    chat.setActiveConversation(mode === 'mine' ? selectedId : null)
    return () => chat.setActiveConversation(null)
  }, [selectedId, mode, chat])

  const list = mode === 'mine' ? chat.conversations : adminList
  const needle = search.trim().toLowerCase()
  const shown = needle ? list.filter((c) => c.name.toLowerCase().includes(needle) || c.members.some((m) => m.name.toLowerCase().includes(needle))) : list
  const directIds = new Set(chat.conversations.filter((c) => c.kind === 'direct').flatMap((c) => c.members.map((m) => m.id)))
  const people = needle && mode === 'mine' ? contacts.filter((p) => p.name.toLowerCase().includes(needle) && !directIds.has(p.id)) : []
  const selected = list.find((c) => c.id === selectedId) ?? null

  const startDirect = async (contact: Contact) => {
    setError('')
    try {
      const conversation = await api<ChatConversation>('/api/chat/conversations', { method: 'POST', body: { kind: 'direct', userId: contact.id } })
      await chat.refresh()
      setSearch('')
      setSelectedId(conversation.id)
    } catch (e) {
      setError(errorText(e))
    }
  }

  const sections: [string, ChatConversation[]][] = mode === 'mine'
    ? [['Direct messages', shown.filter((c) => c.kind === 'direct')], ['Groups', shown.filter((c) => c.kind === 'group')]]
    : [['All conversations in this enterprise', shown]]

  return (
    <div className="flex h-[calc(100svh-var(--header-height)-2rem)] min-h-[30rem] overflow-hidden rounded-xl border bg-card lg:h-[calc(100svh-var(--header-height)-3rem)]">
      <aside className={cn('flex w-full flex-col border-r md:w-80 md:shrink-0', selected && 'hidden md:flex')} aria-label="Conversations">
        <div className="grid gap-2 border-b p-3">
          <div className="flex gap-2">
            <div className="relative flex-1">
              <SearchIcon className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
              <Input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search people and chats" aria-label="Search people and conversations" className="pl-8" />
            </div>
            {canCreateGroups && mode === 'mine' && (
              <Button variant="outline" size="icon" aria-label="New group" title="New group" onClick={() => setNewGroup(true)}><PlusIcon /></Button>
            )}
          </div>
          {isAdmin && (
            <Tabs value={mode} onValueChange={(v) => { setMode(v === 'moderation' ? 'moderation' : 'mine'); setSelectedId(null) }}>
              <TabsList className="w-full">
                <TabsTrigger value="mine">My conversations</TabsTrigger>
                <TabsTrigger value="moderation"><ShieldIcon />Moderation</TabsTrigger>
              </TabsList>
            </Tabs>
          )}
          {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
          {!chat.connected && <p className="text-xs text-muted-foreground">Reconnecting… new messages may be delayed.</p>}
        </div>
        <div className="min-h-0 flex-1 overflow-x-hidden overflow-y-auto p-2">
          {people.length > 0 && (
            <Section title="People">
              {people.map((p) => (
                <button key={p.id} type="button" onClick={() => startDirect(p)} className="flex w-full items-center gap-3 rounded-lg px-2 py-2 text-left hover:bg-muted">
                  <PersonAvatar name={p.name} online={p.online} />
                  <span className="grid min-w-0 grid-cols-[minmax(0,1fr)]">
                    <span className="truncate text-sm font-medium">{p.name}</span>
                    <span className="truncate text-xs text-muted-foreground">{ROLE_LABEL[p.role]}{p.locations.length ? ` · ${p.locations.join(', ')}` : ''}</span>
                  </span>
                </button>
              ))}
            </Section>
          )}
          {sections.map(([title, items]) => items.length > 0 && (
            <Section key={title} title={title}>
              {items.map((c) => <ConversationRow key={c.id} conversation={c} me={user!.id} active={c.id === selectedId} onSelect={() => setSelectedId(c.id)} />)}
            </Section>
          ))}
          {!shown.length && !people.length && (
            <p className="px-2 py-6 text-center text-sm text-muted-foreground">
              {needle ? 'No one matches that search.' : mode === 'mine' ? 'No conversations yet. Search for a coworker to start one.' : 'No conversations in this enterprise yet.'}
            </p>
          )}
        </div>
      </aside>

      <section className={cn('min-w-0 flex-1 flex-col', selected ? 'flex' : 'hidden md:flex')} aria-label="Conversation">
        {selected ? (
          <ChatPane key={`${mode}-${selected.id}`} conversation={selected} moderation={mode === 'moderation'} contacts={contacts} onBack={() => setSelectedId(null)} onLeft={() => setSelectedId(null)} />
        ) : (
          <Empty className="flex-1">
            <EmptyHeader>
              <EmptyMedia variant="icon"><MessageSquareIcon /></EmptyMedia>
              <EmptyTitle>{mode === 'mine' ? 'Select a conversation' : 'Select a conversation to review'}</EmptyTitle>
              <EmptyDescription>
                {mode === 'mine' ? 'Or search for a coworker to send a direct message.' : 'Administrators can read conversations here. Each one you open is recorded in the audit log.'}
              </EmptyDescription>
            </EmptyHeader>
          </Empty>
        )}
      </section>

      {newGroup && (
        <NewGroupDialog
          contacts={contacts}
          onClose={() => setNewGroup(false)}
          onCreated={async (id) => { setNewGroup(false); await chat.refresh(); setSelectedId(id) }}
        />
      )}
    </div>
  )
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="mb-2">
      <h2 className="px-2 py-1 text-xs font-medium text-muted-foreground">{title}</h2>
      <div className="grid gap-0.5">{children}</div>
    </div>
  )
}

function PersonAvatar({ name, online, group = false }: { name: string; online?: boolean; group?: boolean }) {
  return (
    <Avatar className="size-9">
      <AvatarFallback>{group ? <UsersIcon className="size-4" /> : initials(name)}</AvatarFallback>
      {online && <AvatarBadge className="bg-green-600" aria-label="Online" />}
    </Avatar>
  )
}

function ConversationRow({ conversation: c, me, active, onSelect }: { conversation: ChatConversation; me: string; active: boolean; onSelect: () => void }) {
  const other = c.kind === 'direct' ? c.members.find((m) => m.id !== me) : undefined
  const last = c.lastMessage
  const preview = !last ? 'No messages yet' : last.deleted ? 'Message deleted'
    : `${last.senderId === me ? 'You' : c.kind === 'group' ? last.senderName.split(' ')[0] : ''}${last.senderId === me || c.kind === 'group' ? ': ' : ''}${last.body}`
  return (
    <button type="button" onClick={onSelect} aria-current={active || undefined}
      className={cn('flex w-full items-center gap-3 rounded-lg px-2 py-2 text-left hover:bg-muted', active && 'bg-muted')}>
      <PersonAvatar name={c.name} online={other?.online} group={c.kind === 'group'} />
      <span className="grid min-w-0 flex-1 grid-cols-[minmax(0,1fr)]">
        <span className="flex items-baseline gap-2">
          <span className={cn('truncate text-sm', c.unread ? 'font-semibold' : 'font-medium')}>{c.name}</span>
          {last && <span className="ml-auto shrink-0 text-xs text-muted-foreground">{shortTime(last.createdAt)}</span>}
        </span>
        <span className="flex items-center gap-2">
          <span className={cn('truncate text-xs', c.unread ? 'text-foreground' : 'text-muted-foreground')}>{preview}</span>
          {c.unread > 0 && <Badge className="ml-auto h-5 min-w-5 shrink-0 px-1.5" aria-label={`${c.unread} unread`}>{c.unread}</Badge>}
        </span>
      </span>
    </button>
  )
}

function ChatPane({ conversation, moderation, contacts, onBack, onLeft }: {
  conversation: ChatConversation
  moderation: boolean
  contacts: Contact[]
  onBack: () => void
  onLeft: () => void
}) {
  const { user } = useApp()
  const chat = useChat()
  const me = user!.id
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [hasMore, setHasMore] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [draft, setDraft] = useState('')
  const [sending, setSending] = useState(false)
  const [replyTo, setReplyTo] = useState<ChatMessage | null>(null)
  const [editing, setEditing] = useState<ChatMessage | null>(null)
  const [deleting, setDeleting] = useState<ChatMessage | null>(null)
  const [showMembers, setShowMembers] = useState(false)
  const endRef = useRef<HTMLDivElement>(null)
  const lastSeenId = useRef(0)
  const myMember = conversation.members.find((m) => m.id === me)
  // Where the "New messages" divider goes: everything after what was read before opening.
  const [readBeforeOpen] = useState(myMember?.lastReadMessageId ?? 0)
  const base = moderation ? `/api/chat/admin/conversations/${conversation.id}/messages` : `/api/chat/conversations/${conversation.id}/messages`

  const loadLatest = useCallback(async () => {
    try {
      const page = await api<{ messages: ChatMessage[]; hasMore: boolean }>(base)
      setMessages((prev) => {
        // Keep older pages already loaded; replace the latest window.
        const firstNew = page.messages[0]?.id ?? Infinity
        return [...prev.filter((m) => m.id < firstNew), ...page.messages]
      })
      setHasMore((prev) => prev || page.hasMore)
      setError('')
    } catch (e) {
      setError(e instanceof ApiError && e.status === 404 ? 'You no longer have access to this conversation.' : errorText(e))
    } finally {
      setLoading(false)
    }
  }, [base])

  useEffect(() => { void loadLatest() }, [loadLatest])

  useEffect(() => chat.subscribe((event) => {
    if (event.conversationId !== conversation.id) return
    if (event.type === 'message' || event.type === 'message_updated') void loadLatest()
    if (event.type === 'conversation') void loadLatest()
  }), [chat, conversation.id, loadLatest])

  const loadEarlier = async () => {
    if (!messages.length) return
    try {
      const page = await api<{ messages: ChatMessage[]; hasMore: boolean }>(`${base}?before=${messages[0].id}`)
      setMessages((prev) => [...page.messages, ...prev])
      setHasMore(page.hasMore)
    } catch (e) {
      setError(errorText(e))
    }
  }

  // Scroll to the newest message when it arrives.
  const newestId = messages[messages.length - 1]?.id ?? 0
  useEffect(() => {
    if (newestId <= lastSeenId.current) return
    lastSeenId.current = newestId
    endRef.current?.scrollIntoView({ block: 'end' })
  }, [newestId])

  // Mark the newest message read while the conversation is on screen, including when the tab
  // becomes visible again after messages arrived in the background.
  const lastRead = myMember?.lastReadMessageId ?? 0
  useEffect(() => {
    if (moderation || !myMember) return
    const markRead = () => {
      if (document.visibilityState !== 'visible' || newestId <= lastRead) return
      api(`/api/chat/conversations/${conversation.id}/read`, { method: 'POST', body: { messageId: newestId } })
        .then(() => chat.refresh()).catch(() => { /* retried on the next message or visibility change */ })
    }
    markRead()
    document.addEventListener('visibilitychange', markRead)
    return () => document.removeEventListener('visibilitychange', markRead)
  }, [newestId, lastRead, moderation, myMember, conversation.id, chat])

  const submit = async () => {
    const body = draft.trim()
    if (!body || sending) return
    setSending(true)
    setError('')
    try {
      if (editing) {
        await api(`/api/chat/messages/${editing.id}`, { method: 'PATCH', body: { body } })
        setEditing(null)
      } else {
        await api(`/api/chat/conversations/${conversation.id}/messages`, { method: 'POST', body: { body, replyToId: replyTo?.id ?? null } })
        setReplyTo(null)
      }
      setDraft('')
      await loadLatest()
    } catch (e) {
      setError(errorText(e))
    } finally {
      setSending(false)
    }
  }

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault()
      void submit()
    }
    if (e.key === 'Escape' && (editing || replyTo)) {
      setEditing(null)
      setReplyTo(null)
      setDraft('')
    }
  }

  const remove = async (message: ChatMessage) => {
    setDeleting(null)
    try {
      await api(`/api/chat/messages/${message.id}`, { method: 'DELETE' })
      await loadLatest()
    } catch (e) {
      setError(errorText(e))
    }
  }

  const others = conversation.members.filter((m) => m.id !== me)
  const other = conversation.kind === 'direct' ? others[0] : undefined
  const lastMine = [...messages].reverse().find((m) => m.senderId === me && !m.deleted)
  const seenBy = lastMine ? others.filter((m) => m.lastReadMessageId >= lastMine.id) : []
  const subtitle = conversation.kind === 'group'
    ? `${conversation.members.length} members`
    : !conversation.isMember ? 'Direct conversation'
    : other ? `${ROLE_LABEL[other.role]}${other.online ? ' · Online' : ''}` : ''

  return (
    <>
      <header className="flex items-center gap-3 border-b px-3 py-2.5">
        <Button variant="ghost" size="icon" className="md:hidden" aria-label="Back to conversations" onClick={onBack}><ArrowLeftIcon /></Button>
        <PersonAvatar name={conversation.name} online={other?.online} group={conversation.kind === 'group'} />
        <div className="grid min-w-0 flex-1">
          <h2 className="truncate text-sm font-semibold">{conversation.name}</h2>
          <p className="truncate text-xs text-muted-foreground">{subtitle}</p>
        </div>
        {conversation.kind === 'group' && (
          <Button variant="outline" size="sm" onClick={() => setShowMembers(true)}><UsersIcon />Members</Button>
        )}
      </header>

      {moderation && (
        <div className="flex items-center gap-2 border-b bg-muted px-4 py-2 text-xs text-muted-foreground">
          <EyeIcon className="size-4" />Viewing as an administrator (read-only). This access is recorded in the audit log.
        </div>
      )}

      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-3" role="log" aria-live="polite" aria-label={`Messages with ${conversation.name}`}>
        {hasMore && (
          <div className="mb-3 text-center">
            <Button variant="ghost" size="sm" onClick={loadEarlier}>Load earlier messages</Button>
          </div>
        )}
        {loading && <p className="text-center text-sm text-muted-foreground">Loading messages…</p>}
        {!loading && !messages.length && !error && (
          <p className="py-8 text-center text-sm text-muted-foreground">No messages yet. Say hello.</p>
        )}
        <ol className="grid gap-3">
          {messages.map((m, i) => {
            const mine = m.senderId === me
            const showDivider = !moderation && readBeforeOpen > 0 && m.id > readBeforeOpen && !mine && (i === 0 || messages[i - 1].id <= readBeforeOpen)
            return (
              <li key={m.id} className="grid gap-3">
                {showDivider && (
                  <div className="flex items-center gap-2 text-xs font-medium text-primary" role="separator">
                    <span className="h-px flex-1 bg-primary/40" />New messages<span className="h-px flex-1 bg-primary/40" />
                  </div>
                )}
                <MessageBubble
                  message={m}
                  mine={mine}
                  showSender={conversation.kind === 'group' || !mine}
                  readOnly={moderation}
                  onReply={() => { setEditing(null); setReplyTo(m) }}
                  onEdit={() => { setReplyTo(null); setEditing(m); setDraft(m.body ?? '') }}
                  onDelete={() => setDeleting(m)}
                />
                {lastMine?.id === m.id && seenBy.length > 0 && (
                  <p className="-mt-2 text-right text-xs text-muted-foreground">
                    {conversation.kind === 'direct' ? 'Seen' : `Seen by ${seenBy.length === others.length ? 'everyone' : seenBy.map((s) => s.name.split(' ')[0]).join(', ')}`}
                  </p>
                )}
              </li>
            )
          })}
        </ol>
        <div ref={endRef} />
      </div>

      {error && <p role="alert" className="border-t px-4 py-2 text-sm text-destructive">{error}</p>}

      {!moderation && myMember && (
        <div className="border-t p-3">
          {(replyTo || editing) && (
            <div className="mb-2 flex items-start gap-2 rounded-md border-l-2 border-primary bg-muted px-3 py-1.5 text-xs">
              <div className="min-w-0 flex-1">
                <p className="font-medium">{editing ? 'Editing your message' : `Replying to ${replyTo!.senderName}`}</p>
                <p className="truncate text-muted-foreground">{(editing ?? replyTo)!.body}</p>
              </div>
              <button type="button" aria-label="Cancel" onClick={() => { setReplyTo(null); if (editing) { setEditing(null); setDraft('') } }}><XIcon className="size-4" /></button>
            </div>
          )}
          <div className="flex items-end gap-2">
            <Textarea
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={onKeyDown}
              rows={1}
              maxLength={4000}
              placeholder={`Message ${conversation.name}`}
              aria-label="Message"
              className="max-h-40 min-h-10 resize-none"
            />
            <Button size="icon" aria-label={editing ? 'Save edit' : 'Send'} onClick={submit} disabled={!draft.trim() || sending}><SendIcon /></Button>
          </div>
          <p className="mt-1 hidden text-xs text-muted-foreground sm:block">Enter to send · Shift + Enter for a new line</p>
        </div>
      )}

      {showMembers && (
        <MembersDialog conversation={conversation} contacts={contacts} moderation={moderation} onClose={() => setShowMembers(false)} onLeft={onLeft} />
      )}

      {deleting && (
        <Dialog open onOpenChange={(o) => !o && setDeleting(null)}>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>Delete this message?</DialogTitle>
              <DialogDescription>Everyone in the conversation will see “Message deleted” instead. This can't be undone.</DialogDescription>
            </DialogHeader>
            <DialogFooter>
              <Button variant="outline" onClick={() => setDeleting(null)}>Cancel</Button>
              <Button variant="destructive" onClick={() => remove(deleting)}>Delete</Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      )}
    </>
  )
}

function MessageBubble({ message: m, mine, showSender, readOnly, onReply, onEdit, onDelete }: {
  message: ChatMessage
  mine: boolean
  showSender: boolean
  readOnly: boolean
  onReply: () => void
  onEdit: () => void
  onDelete: () => void
}) {
  return (
    <div className={cn('group flex items-start gap-1', mine ? 'flex-row-reverse' : 'flex-row')}>
      <div className={cn('grid max-w-[min(32rem,85%)] gap-1', mine && 'justify-items-end')}>
        {showSender && (
          <p className="text-xs text-muted-foreground">
            <span className="font-medium text-foreground">{mine ? 'You' : m.senderName}</span> · <time dateTime={m.createdAt} title={fullTime(m.createdAt)}>{shortTime(m.createdAt)}</time>
          </p>
        )}
        <div className={cn('rounded-2xl px-3 py-2 text-sm', mine ? 'bg-primary text-primary-foreground' : 'bg-muted', m.deleted && 'bg-transparent text-muted-foreground italic ring-1 ring-border')}>
          {m.replyTo && (
            <div className={cn('mb-1 border-l-2 pl-2 text-xs', mine ? 'border-primary-foreground/60 opacity-90' : 'border-primary/60 text-muted-foreground')}>
              <span className="font-medium">{m.replyTo.senderName}</span>
              <p className="line-clamp-2">{m.replyTo.deleted ? 'Message deleted' : m.replyTo.body}</p>
            </div>
          )}
          <p className="break-words whitespace-pre-wrap">{m.deleted ? 'Message deleted' : m.body}</p>
        </div>
        {!showSender && (
          <time className="text-xs text-muted-foreground" dateTime={m.createdAt} title={fullTime(m.createdAt)}>{shortTime(m.createdAt)}</time>
        )}
        {m.editedAt && !m.deleted && <span className="text-xs text-muted-foreground">Edited</span>}
      </div>
      {!readOnly && !m.deleted && (
        <DropdownMenu>
          <DropdownMenuTrigger render={<Button variant="ghost" size="icon" className="size-7 opacity-0 group-hover:opacity-100 focus-visible:opacity-100 aria-expanded:opacity-100" aria-label="Message actions" />}>
            <MoreHorizontalIcon />
          </DropdownMenuTrigger>
          <DropdownMenuContent align={mine ? 'end' : 'start'}>
            <DropdownMenuItem onClick={onReply}><CornerUpLeftIcon />Reply</DropdownMenuItem>
            {mine && <DropdownMenuItem onClick={onEdit}><PencilIcon />Edit</DropdownMenuItem>}
            {mine && <DropdownMenuItem variant="destructive" onClick={onDelete}><Trash2Icon />Delete</DropdownMenuItem>}
          </DropdownMenuContent>
        </DropdownMenu>
      )}
    </div>
  )
}

function ContactPicker({ contacts, selected, onToggle }: { contacts: Contact[]; selected: Set<string>; onToggle: (id: string, on: boolean) => void }) {
  const [filter, setFilter] = useState('')
  const shown = contacts.filter((c) => c.name.toLowerCase().includes(filter.trim().toLowerCase()))
  return (
    <div className="grid gap-2">
      <Input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Search people" aria-label="Search people to add" />
      <div className="max-h-64 overflow-y-auto rounded-md border">
        {shown.map((c) => (
          <label key={c.id} className="flex cursor-pointer items-center gap-3 border-b px-3 py-2 last:border-b-0 hover:bg-muted">
            <Checkbox checked={selected.has(c.id)} onCheckedChange={(on) => onToggle(c.id, !!on)} aria-label={c.name} />
            <span className="grid min-w-0 grid-cols-[minmax(0,1fr)]">
              <span className="truncate text-sm">{c.name}</span>
              <span className="truncate text-xs text-muted-foreground">{ROLE_LABEL[c.role]}{c.locations.length ? ` · ${c.locations.join(', ')}` : ''}</span>
            </span>
          </label>
        ))}
        {!shown.length && <p className="p-3 text-sm text-muted-foreground">No one you can add matches that search.</p>}
      </div>
    </div>
  )
}

function NewGroupDialog({ contacts, onClose, onCreated }: { contacts: Contact[]; onClose: () => void; onCreated: (id: number) => void }) {
  const [title, setTitle] = useState('')
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const toggle = (id: string, on: boolean) => setSelected((prev) => {
    const next = new Set(prev)
    if (on) next.add(id)
    else next.delete(id)
    return next
  })
  const create = async () => {
    setSaving(true)
    setError('')
    try {
      const conversation = await api<ChatConversation>('/api/chat/conversations', { method: 'POST', body: { kind: 'group', title, memberIds: [...selected] } })
      onCreated(conversation.id)
    } catch (e) {
      setError(errorText(e))
      setSaving(false)
    }
  }
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>New group</DialogTitle>
          <DialogDescription>You can add the people your role and stores let you message.</DialogDescription>
        </DialogHeader>
        <div className="grid gap-3">
          <Input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Group name" aria-label="Group name" maxLength={120} />
          <ContactPicker contacts={contacts} selected={selected} onToggle={toggle} />
          {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button onClick={create} disabled={saving || !title.trim() || !selected.size}>Create group ({selected.size})</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function MembersDialog({ conversation, contacts, moderation, onClose, onLeft }: {
  conversation: ChatConversation
  contacts: Contact[]
  moderation: boolean
  onClose: () => void
  onLeft: () => void
}) {
  const { user } = useApp()
  const chat = useChat()
  const me = user!.id
  const [adding, setAdding] = useState<Set<string>>(new Set())
  const [error, setError] = useState('')
  const memberIds = useMemo(() => new Set(conversation.members.map((m) => m.id)), [conversation.members])
  const canAdd = !moderation && conversation.isMember && GROUP_CREATORS.includes(user!.role)
  const canRemove = conversation.createdBy === me || user!.role === 'admin'
  const candidates = contacts.filter((c) => !memberIds.has(c.id))

  const run = async (action: () => Promise<unknown>) => {
    setError('')
    try {
      await action()
      await chat.refresh()
    } catch (e) {
      setError(errorText(e))
    }
  }
  const remove = (id: string) => run(async () => {
    await api(`/api/chat/conversations/${conversation.id}/members/${encodeURIComponent(id)}`, { method: 'DELETE' })
    if (id === me) { onClose(); onLeft() }
  })
  const add = () => run(async () => {
    await api(`/api/chat/conversations/${conversation.id}/members`, { method: 'POST', body: { userIds: [...adding] } })
    setAdding(new Set())
  })

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{conversation.name}</DialogTitle>
          <DialogDescription>{conversation.members.length} members</DialogDescription>
        </DialogHeader>
        <ul className="max-h-60 overflow-y-auto rounded-md border">
          {conversation.members.map((m) => (
            <li key={m.id} className="flex items-center gap-3 border-b px-3 py-2 last:border-b-0">
              <PersonAvatar name={m.name} online={m.online} />
              <span className="grid min-w-0 flex-1 grid-cols-[minmax(0,1fr)]">
                <span className="truncate text-sm">{m.name}{m.id === me ? ' (you)' : ''}</span>
                <span className="text-xs text-muted-foreground">{ROLE_LABEL[m.role]}{m.id === conversation.createdBy ? ' · Created the group' : ''}</span>
              </span>
              {m.id === me && conversation.isMember && !moderation
                ? <Button variant="outline" size="sm" onClick={() => remove(me)}>Leave</Button>
                : canRemove && m.id !== me && <Button variant="ghost" size="sm" onClick={() => remove(m.id)}>Remove</Button>}
            </li>
          ))}
        </ul>
        {canAdd && candidates.length > 0 && (
          <div className="grid gap-2">
            <h3 className="text-sm font-medium">Add people</h3>
            <ContactPicker contacts={candidates} selected={adding} onToggle={(id, on) => setAdding((prev) => {
              const next = new Set(prev)
              if (on) next.add(id)
              else next.delete(id)
              return next
            })} />
            <Button onClick={add} disabled={!adding.size}>Add {adding.size || ''}</Button>
          </div>
        )}
        {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      </DialogContent>
    </Dialog>
  )
}
