import { useEffect, useRef, useState } from 'react'
import PageHeader from '../layout/PageHeader.jsx'
import AiMessage, { SparkleTile } from './AiMessage.jsx'
import Button from '../ui/Button.jsx'
import Card from '../ui/Card.jsx'
import ChatBubble from '../ui/ChatBubble.jsx'
import Dialog from '../ui/Dialog.jsx'
import Icon from '../ui/Icon.jsx'
import Notice from '../ui/Notice.jsx'
import { Empty, ErrorState, Loading } from '../ui/Status.jsx'
import { useToast } from '../ui/Toast.jsx'
import { useAuth } from '../../auth/AuthContext.jsx'
import { api } from '../../lib/api.js'
import { clockTime, relativeDate } from '../../lib/dates.js'
import { useApi } from '../../lib/useApi.js'

const PENDING_ID = 'pending'

function ThreadList({ threads, activeId, onSelect, onDelete, describe }) {
  return (
    <Card as="nav" aria-label="Conversations" className="box-border min-w-0 flex-[1_1_220px] gap-1 self-start p-[18px]">
      <h2 className="m-0 mb-2 text-base font-bold">Conversations</h2>
      {threads.length === 0 && <Empty>No conversations yet.</Empty>}
      {threads.map((thread) => {
        const active = thread.id === activeId
        const about = describe?.(thread)
        return (
          <div key={thread.id} className={`group flex items-center gap-1 rounded-xl ${active ? 'bg-teal-soft' : 'hover:bg-surface-sunk'}`}>
            <button type="button" onClick={() => onSelect(thread.id)} aria-current={active ? 'true' : undefined}
              className="flex min-w-0 flex-1 cursor-pointer flex-col gap-0.5 border-0 bg-transparent px-3 py-2.5 text-left text-navy">
              <span className="truncate text-sm font-semibold">{thread.title}</span>
              <span className="text-xs text-muted">{about ? `${about} · ` : ''}{relativeDate(thread.updatedAt)}</span>
            </button>
            <button type="button" aria-label={`Delete conversation "${thread.title}"`} onClick={() => onDelete(thread)}
              className="hit-44 mr-1 flex size-8 shrink-0 cursor-pointer items-center justify-center rounded-lg border-0 bg-transparent text-muted hover:bg-surface">
              <Icon name="x" size={15} />
            </button>
          </div>
        )
      })}
    </Card>
  )
}

function Composer({ context, draft, setDraft, pending, onSend, inputRef, texts }) {
  if (!context.enabled) return texts.disabled
  const submit = (event) => { event.preventDefault(); onSend(draft) }
  return (
    <div className="flex flex-col gap-2.5">
      <div className="flex flex-wrap gap-2">
        {context.prompts.map((prompt) => (
          <button key={prompt} type="button" onClick={() => { setDraft(prompt); inputRef.current?.focus() }}
            className="min-h-10 cursor-pointer rounded-full border border-line bg-surface px-3.5 text-[13px] font-semibold text-navy hover:bg-surface-sunk">
            {prompt}
          </button>
        ))}
      </div>
      <form className="flex items-end gap-2.5" onSubmit={submit}>
        <label htmlFor="ai-question" className="sr-only">{texts.inputLabel}</label>
        <textarea id="ai-question" ref={inputRef} rows={1} maxLength={1000} value={draft} disabled={pending}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => { if (event.key === 'Enter' && !event.shiftKey) submit(event) }}
          placeholder={texts.placeholder}
          className="box-border max-h-40 min-h-12 min-w-0 flex-1 resize-y rounded-xl border border-line bg-surface-sunk px-4 py-3 text-sm leading-normal text-navy disabled:opacity-60" />
        <button type="submit" aria-label="Send question" disabled={pending || !draft.trim()}
          className="flex size-12 shrink-0 cursor-pointer items-center justify-center rounded-xl border-0 bg-ink disabled:cursor-not-allowed disabled:opacity-50">
          <Icon name="send" color="var(--color-surface)" strokeWidth={2.2} />
        </button>
      </form>
      <span className="text-xs text-muted">
        {texts.disclaimer} · {context.remainingToday} of {context.dailyLimit} questions left today
      </span>
    </div>
  )
}

// The AI chat shared by the student advisor (spec 13) and the advisors' assistant (spec 40): thread list, messages
// with citations, composer and delete dialog, against `basePath` (…/context, …/threads, …/messages).
// `newThreadBody` adds fields to a new thread (the advisor's selected advisee); `aside(context, activeThread)` renders
// the right-hand panel; `onActiveChange(thread)` reports the open thread.
export default function ChatView({ basePath, title, subtitle, texts, initialDraft = '', newThreadBody, aside, describeThread,
  onActiveChange, headerNote }) {
  const { user } = useAuth()
  const toast = useToast()
  const context = useApi(`${basePath}/context`)
  const threads = useApi(`${basePath}/threads`)
  const [activeId, setActiveId] = useState(null)
  const thread = useApi(activeId ? `${basePath}/threads/${activeId}` : null)
  const [messages, setMessages] = useState([])
  const [draft, setDraft] = useState(initialDraft)
  const [pending, setPending] = useState(false)
  const [sendError, setSendError] = useState(null)
  const [deleting, setDeleting] = useState(null)
  const logRef = useRef(null)
  const inputRef = useRef(null)

  const active = threads.data?.threads.find((t) => t.id === activeId)
  useEffect(() => { if (thread.data) setMessages(thread.data.messages) }, [thread.data])
  useEffect(() => {
    const log = logRef.current
    if (log) log.scrollTop = log.scrollHeight
  }, [messages, pending])
  useEffect(() => { onActiveChange?.(active ?? null) }, [active, onActiveChange])

  const error = context.error ?? threads.error
  if (error) {
    return (
      <>
        <PageHeader title={title} />
        <ErrorState message={error.message} onRetry={() => { context.reload(); threads.reload() }} />
      </>
    )
  }
  if (!context.data || !threads.data) return <Loading label={`Loading the ${title}…`} />

  const startNew = () => {
    setActiveId(null)
    setMessages([])
    setSendError(null)
    inputRef.current?.focus()
  }

  const send = async (raw) => {
    const text = raw.trim()
    if (!text || pending) return
    setPending(true)
    setSendError(null)
    setDraft('')
    setMessages((current) => [...current, { id: PENDING_ID, role: 'user', text, createdAt: new Date().toISOString() }])
    try {
      if (activeId) {
        const result = await api(`${basePath}/threads/${activeId}/messages`, { method: 'POST', body: { text } })
        setMessages((current) => [...current.filter((m) => m.id !== PENDING_ID), result.userMessage, result.reply])
      } else {
        const result = await api(`${basePath}/threads`, { method: 'POST', body: { text, ...newThreadBody } })
        setMessages(result.messages)
        setActiveId(result.thread.id)
      }
      threads.reload()
    } catch (err) {
      setMessages((current) => current.filter((m) => m.id !== PENDING_ID))
      setDraft(text)
      setSendError(err.message)
    } finally {
      setPending(false)
      context.reload()
    }
  }

  const rate = async (message, helpful) => {
    const rating = helpful == null ? null : helpful ? 1 : -1
    setMessages((current) => current.map((m) => (m.id === message.id ? { ...m, rating } : m)))
    try {
      await api(`${basePath}/messages/${message.id}/rating`, { method: 'POST', body: { helpful } })
    } catch (err) {
      toast.show({ message: err.message })
    }
  }

  const report = async (message, issue) => {
    await api(`${basePath}/messages/${message.id}/flag`, { method: 'POST', body: { issue } })
    toast.show({ message: 'Thanks — an administrator will review this answer.' })
  }

  const confirmDelete = async () => {
    const target = deleting
    setDeleting(null)
    try {
      await api(`${basePath}/threads/${target.id}`, { method: 'DELETE' })
      if (target.id === activeId) startNew()
      threads.reload()
      toast.show({ message: 'Conversation deleted' })
    } catch (err) {
      toast.show({ message: err.message })
    }
  }

  return (
    <>
      <PageHeader title={title} subtitle={subtitle}
        initials={user?.initials} actions={<Button onClick={startNew}><Icon name="plus" size={18} />New conversation</Button>} />

      <div className="flex flex-wrap items-start gap-5">
        <ThreadList threads={threads.data.threads} activeId={activeId} describe={describeThread}
          onSelect={(id) => { if (id !== activeId) { setMessages([]); setActiveId(id) } setSendError(null) }} onDelete={setDeleting} />

        <Card as="section" aria-label="Conversation" className="box-border min-h-[560px] min-w-0 flex-[3_1_460px] gap-0 p-0">
          <div className="flex items-center gap-3 border-b border-canvas px-6 py-4">
            <SparkleTile />
            <div className="flex min-w-0 flex-col">
              <span className="truncate text-[15px] font-bold">{active?.title ?? 'New conversation'}</span>
              <span className="text-xs text-muted">{active ? `Updated ${relativeDate(active.updatedAt).toLowerCase()}` : texts.newHint}</span>
            </div>
            {headerNote && <div className="ml-auto">{headerNote}</div>}
          </div>

          <div ref={logRef} aria-live="polite" className="flex max-h-[60vh] min-h-[280px] flex-1 flex-col gap-[18px] overflow-y-auto p-6">
            {thread.loading && messages.length === 0 && <Loading label="Loading conversation…" />}
            {thread.error && <Notice tone="pink">{thread.error.message}</Notice>}
            {!activeId && messages.length === 0 && (
              <div className="m-auto flex max-w-[420px] flex-col items-center gap-3 text-center">
                <SparkleTile size="size-11" />
                <p className="m-0 text-sm leading-relaxed text-muted">{texts.empty}</p>
              </div>
            )}
            {messages.map((message) => (message.role === 'user'
              ? <ChatBubble key={message.id} mine time={message.id === PENDING_ID ? 'Sending…' : clockTime(message.createdAt)}>{message.text}</ChatBubble>
              : <AiMessage key={message.id} message={message} time={clockTime(message.createdAt)}
                  onRate={(helpful) => rate(message, helpful)} onReport={(issue) => report(message, issue)} />))}
            {pending && (
              <div className="flex items-center gap-3" role="status">
                <SparkleTile />
                <span className="rounded-[16px_16px_16px_4px] bg-surface-sunk px-4 py-3 text-sm text-muted">Thinking…</span>
              </div>
            )}
          </div>

          <div className="flex flex-col gap-3 border-t border-canvas px-6 py-4">
            {sendError && <Notice tone="pink">{sendError}</Notice>}
            <Composer context={context.data} draft={draft} setDraft={setDraft} pending={pending} onSend={send} inputRef={inputRef} texts={texts} />
          </div>
        </Card>

        {aside?.(context.data, active ?? null)}
      </div>

      <Dialog open={Boolean(deleting)} onClose={() => setDeleting(null)} title="Delete this conversation?"
        actions={<>
          <Button variant="secondary" onClick={() => setDeleting(null)}>Cancel</Button>
          <Button variant="danger" onClick={confirmDelete}>Delete</Button>
        </>}>
        <p className="m-0 text-sm text-muted">“{deleting?.title}” will be removed for good.</p>
      </Dialog>
    </>
  )
}
