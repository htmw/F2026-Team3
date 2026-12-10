import { useState } from 'react'
import Button from '../ui/Button.jsx'
import Card from '../ui/Card.jsx'
import ConfirmInline from '../ui/ConfirmInline.jsx'
import Notice from '../ui/Notice.jsx'
import Pill from '../ui/Pill.jsx'
import SegmentedTabs from '../ui/Tabs.jsx'
import { Empty, ErrorState, Loading } from '../ui/Status.jsx'
import { useToast } from '../ui/Toast.jsx'
import KnowledgeUpload, { AUDIENCES, CATEGORIES } from './KnowledgeUpload.jsx'
import { api, apiUrl, errorText } from '../../lib/api.js'
import { relativeDate } from '../../lib/dates.js'
import { KNOWLEDGE_STATUS_TONE } from '../../lib/status.js'
import { useApi } from '../../lib/useApi.js'

const label = (list, value) => list.find((item) => item.value === value)?.label ?? value
const longDate = (ymd) => new Date(`${ymd}T00:00:00`).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })
const size = (bytes) => (bytes == null ? '' : bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / 1024 / 1024).toFixed(1)} MB`)
const TYPE_LABEL = { pdf: 'PDF', docx: 'Word', markdown: 'Markdown', html: 'HTML', text: 'Text' }

// Detail panel of one knowledge document (spec 39 §2): metadata, actions, passages and versions.
export default function KnowledgeDetail({ id, onChanged }) {
  const toast = useToast()
  const { data: doc, error, reload, setData } = useApi(`/admin/knowledge/${id}`)
  const [tab, setTab] = useState('Passages')
  const [busy, setBusy] = useState(null)
  const [versionOpen, setVersionOpen] = useState(false)

  if (error && !doc) return <ErrorState message={error.message} onRetry={reload} />
  if (!doc) return <Card><Loading label="Loading document…" /></Card>

  const changed = (next, message) => {
    setData(next)
    onChanged()
    if (message) toast.show({ message })
  }

  const act = async (action, message) => {
    setBusy(action)
    try {
      changed(await api(`/admin/knowledge/${doc.id}/${action}`, { method: 'POST' }), message)
    } catch (err) {
      toast.show({ message: errorText(err) })
    } finally {
      setBusy(null)
    }
  }

  const remove = async () => {
    try {
      await api(`/admin/knowledge/${doc.id}`, { method: 'DELETE' })
      toast.show({ message: `Deleted "${doc.title}"` })
      onChanged(null)
    } catch (err) {
      toast.show({ message: errorText(err) })
      return false
    }
  }

  const current = doc.versions.find((v) => v.current)
  const rows = [
    ['Category', label(CATEGORIES, doc.category)],
    ['Audience', label(AUDIENCES, doc.audience)],
    ['Owner / department', doc.owner ?? '—'],
    ['Effective', `${longDate(doc.effectiveFrom)} – ${doc.effectiveTo ? longDate(doc.effectiveTo) : 'no end date'}`],
    ['Source file', current ? `${current.sourceName} · ${TYPE_LABEL[current.contentType] ?? 'Unknown'} · ${size(doc.sizeBytes)}` : '—'],
    ['Uploaded by', doc.uploadedBy ?? 'Acadmate'],
    ['Approved by', doc.approvedBy ? `${doc.approvedBy} · ${relativeDate(doc.approvedAt)}` : 'Not approved yet'],
    ['Passages', doc.passages],
  ]
  const canApprove = doc.approvalStatus === 'draft' && doc.processingStatus === 'ready'

  return (
    <Card as="aside" aria-label="Document details" className="gap-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h2 className="m-0 text-lg font-bold">{doc.title}</h2>
        <Pill tone={KNOWLEDGE_STATUS_TONE[doc.status]}>{doc.status}</Pill>
      </div>
      {doc.system && (
        <Notice tone="indigo">Generated from the published catalog. Change the catalog in Courses &amp; catalog; it syncs here on publish.</Notice>
      )}
      {doc.error && <Notice tone="pink" role="alert">{doc.error}</Notice>}
      <dl className="m-0 grid grid-cols-[minmax(110px,auto)_1fr] gap-x-4 gap-y-2 text-sm">
        {rows.map(([key, value]) => (
          <div key={key} className="contents">
            <dt className="text-muted">{key}</dt>
            <dd className="m-0 break-words">{value}</dd>
          </div>
        ))}
        {doc.sourceUrl && (
          <div className="contents">
            <dt className="text-muted">Source URL</dt>
            <dd className="m-0 break-all"><a href={doc.sourceUrl} target="_blank" rel="noreferrer" className="text-accent">{doc.sourceUrl}</a></dd>
          </div>
        )}
      </dl>

      <div className="flex flex-wrap gap-2">
        {canApprove && (
          <Button size="sm" onClick={() => act('approve', `Approved "${doc.title}"`)} disabled={busy != null}>
            {busy === 'approve' ? 'Approving…' : 'Approve'}
          </Button>
        )}
        {!doc.system && doc.approvalStatus !== 'archived' && (
          <Button variant="secondary" size="sm" onClick={() => act('archive', `Archived "${doc.title}"`)} disabled={busy != null}>
            {busy === 'archive' ? 'Archiving…' : 'Archive'}
          </Button>
        )}
        {doc.approvalStatus === 'archived' && (
          <Button variant="secondary" size="sm" onClick={() => act('restore', `Restored "${doc.title}" as a draft`)} disabled={busy != null}>
            Restore
          </Button>
        )}
        {!doc.system && (
          <Button variant="secondary" size="sm" onClick={() => setVersionOpen(true)}>Upload new version</Button>
        )}
        {(doc.processingStatus === 'failed' || doc.versions[0]?.status === 'failed') && (
          <Button variant="secondary" size="sm" onClick={() => act('reprocess', 'Reprocessed')} disabled={busy != null}>
            {busy === 'reprocess' ? 'Reprocessing…' : 'Reprocess'}
          </Button>
        )}
        {!doc.system && doc.approvalStatus !== 'approved' && (
          <ConfirmInline label="Delete" confirmLabel="Delete" busyLabel="Deleting…"
            warning={`Delete "${doc.title}"? This removes every version and can't be undone.`} onConfirm={remove} />
        )}
      </div>

      <SegmentedTabs label="Document sections" value={tab} onChange={setTab}
        options={[{ value: 'Passages', label: 'Passages', count: doc.passages }, { value: 'Versions', label: 'Versions', count: doc.versions.length }]} />
      {tab === 'Passages' ? (
        doc.passagesPreview.length === 0 ? <Empty>No passages yet.</Empty> : (
          <ol className="m-0 flex list-none flex-col gap-2 p-0">
            {doc.passagesPreview.map((p) => (
              <li key={p.id} className="rounded-xl bg-surface-sunk px-3 py-2.5 text-[13px]">
                <div className="mb-1 text-xs font-semibold text-muted">
                  {p.heading ?? 'No heading'}{p.pageNumber != null && ` · page ${p.pageNumber}`}
                </div>
                <p className="m-0 line-clamp-4 text-slate">{p.preview}</p>
              </li>
            ))}
            {doc.passages > doc.passagesPreview.length && (
              <li className="text-xs text-muted">Showing the first {doc.passagesPreview.length} of {doc.passages} passages.</li>
            )}
          </ol>
        )
      ) : (
        <ul className="m-0 flex list-none flex-col gap-2 p-0">
          {doc.versions.map((v) => (
            <li key={v.id} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-line px-3 py-2.5 text-[13px]">
              <div className="flex flex-col gap-0.5">
                <span className="font-semibold">v{v.version} · {v.sourceName}</span>
                <span className="text-xs text-muted">
                  {v.uploadedBy ?? 'Acadmate'} · {relativeDate(v.createdAt)} · {v.status === 'failed' ? v.error : `${v.passages} passages`}
                </span>
              </div>
              <div className="flex items-center gap-2">
                {v.current && <Pill tone="navy">Current</Pill>}
                {v.status === 'failed' && <Pill tone="pink">Failed</Pill>}
                <a href={apiUrl(`/admin/knowledge/${doc.id}/versions/${v.id}/file`)} className="text-xs font-semibold text-accent">Download</a>
              </div>
            </li>
          ))}
        </ul>
      )}

      <KnowledgeUpload open={versionOpen} onClose={() => setVersionOpen(false)} documentId={doc.id} documentTitle={doc.title}
        onDone={(next) => {
          setVersionOpen(false)
          const latest = next.versions[0]
          changed(next, latest.status === 'failed'
            ? `Version ${latest.version} couldn't be read: ${latest.error}`
            : `Version ${latest.version} indexed: ${latest.passages} passages.${next.approvalStatus === 'approved' ? '' : ' Approve it to make it available to the AI advisor.'}`)
        }} />
    </Card>
  )
}
