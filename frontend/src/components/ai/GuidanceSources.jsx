import { useEffect, useState } from 'react'
import Card, { CardHeader } from '../ui/Card.jsx'
import Button from '../ui/Button.jsx'
import Notice from '../ui/Notice.jsx'
import { Field, TextInput, Textarea } from '../ui/Field.jsx'
import { api } from '../../lib/api.js'
import { useApi } from '../../lib/useApi.js'

export default function GuidanceSources() {
  const { data, error, reload } = useApi('/admin/knowledge')
  const [selected, setSelected] = useState('')
  const [review, setReview] = useState(null)
  const [title, setTitle] = useState('')
  const [text, setText] = useState('')
  const [version, setVersion] = useState('')
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const [confirmed, setConfirmed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [failure, setFailure] = useState('')
  const [revision, setRevision] = useState(0)
  useEffect(() => {
    setReview(null); setConfirmed(false); setVersion(''); setStart(''); setEnd(''); setFailure('')
    if (!selected) return
    const controller = new AbortController()
    api(`/admin/knowledge/${selected}/review`, { signal: controller.signal }).then(setReview)
      .catch(err => { if (err.name !== 'AbortError') setFailure(err.message) })
    return () => controller.abort()
  }, [selected, revision])
  async function run(work) {
    setBusy(true); setFailure(''); setMessage('')
    try { await work() } catch (err) { setFailure(err.message) } finally { setBusy(false) }
  }
  const upload = event => {
    event.preventDefault()
    run(async () => {
      const result = await api('/admin/knowledge', { method: 'POST', contentType: 'application/octet-stream',
        headers: { 'X-Knowledge-Meta': encodeURIComponent(JSON.stringify({ title: title.trim(), category: 'advising', audience: 'students' })), 'X-Filename': 'academic-guidance.txt' },
        body: new TextEncoder().encode(text) })
      setSelected(String(result.id)); reload(); setText(''); setMessage('Uploaded for review. It is not approved for answers yet.')
    })
  }
  const approve = () => run(async () => {
    await api(`/admin/knowledge/${selected}/approval`, { method: 'POST', body: { version: version.trim(),
      sha256: review.sha256, effectiveFrom: start, effectiveUntil: end || null } })
    setRevision(n => n + 1); setMessage('Approval saved. Only current, matching source content can be used in answers.')
  })
  const revoke = () => run(async () => {
    await api(`/admin/knowledge/${selected}/approval`, { method: 'DELETE' })
    setRevision(n => n + 1); setMessage('Approval revoked. This source is no longer available for answers.')
  })
  return <Card as="section" className="gap-4" aria-label="Approved academic guidance">
    <CardHeader title="Academic guidance sources" subtitle="Review source text before making it available to students. Uploading does not approve a document." />
    {(error || failure) && <Notice tone="pink" role="alert">{failure || error.message}</Notice>}
    {message && <p role="status">{message}</p>}
    <form onSubmit={upload} className="flex flex-col gap-3">
      <Field id="guidance-title" label="Document title"><TextInput id="guidance-title" maxLength={200} value={title} onChange={e => setTitle(e.target.value)} disabled={busy} /></Field>
      <Field id="guidance-text" label="Source text"><Textarea id="guidance-text" rows={4} value={text} onChange={e => setText(e.target.value)} disabled={busy} /></Field>
      <p className="text-sm text-muted">Paste authorized academic guidance as plain text. Do not include student records or private information.</p>
      <Button type="submit" disabled={busy || !title.trim() || !text.trim()}>Upload for review</Button>
    </form>
    <label htmlFor="guidance-document">Review a document</label>
    <select id="guidance-document" value={selected} disabled={busy} onChange={e => setSelected(e.target.value)} className="rounded-xl border border-line p-3">
      <option value="">Select a document</option>
      {data?.documents.map(doc => <option key={doc.id} value={doc.id}>{doc.title} ({doc.status})</option>)}
    </select>
    {review && <div className="flex flex-col gap-3">
      <h3>{review.title}</h3>
      <p>{review.approval ? `Approval recorded: version ${review.approval.version}, effective ${review.approval.effective_from}${review.approval.effective_until ? ` to ${review.approval.effective_until}` : ''}. Dates and content are checked again for each answer.` : 'Not approved for student answers.'}</p>
      <div className="max-h-64 overflow-auto rounded-xl border border-line p-3" aria-label="Document preview">{review.chunks.map(chunk => <p key={chunk.index} className="whitespace-pre-wrap">{chunk.text}</p>)}</div>
      <Field id="guidance-version" label="Version"><TextInput id="guidance-version" value={version} maxLength={80} disabled={busy} onChange={e => setVersion(e.target.value)} /></Field>
      <Field id="guidance-start" label="Effective from"><TextInput id="guidance-start" type="date" value={start} disabled={busy} onChange={e => setStart(e.target.value)} /></Field>
      <Field id="guidance-end" label="Effective until (optional)"><TextInput id="guidance-end" type="date" value={end} disabled={busy} onChange={e => setEnd(e.target.value)} /></Field>
      <label><input type="checkbox" checked={confirmed} disabled={busy} onChange={e => setConfirmed(e.target.checked)} /> I reviewed this text and confirm it is authorized for student guidance.</label>
      <div className="flex flex-wrap gap-3"><Button onClick={approve} disabled={busy || review.status !== 'ready' || !confirmed || !version.trim() || !start || (end && end < start)}>Approve reviewed version</Button>
      {review.approval && <Button variant="secondary" onClick={revoke} disabled={busy}>Revoke approval</Button>}</div>
    </div>}
  </Card>
}
