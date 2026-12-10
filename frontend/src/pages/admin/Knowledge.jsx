import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import PageHeader from '../../components/layout/PageHeader.jsx'
import KnowledgeDetail from '../../components/admin/KnowledgeDetail.jsx'
import KnowledgeUpload, { AUDIENCES, CATEGORIES } from '../../components/admin/KnowledgeUpload.jsx'
import Button from '../../components/ui/Button.jsx'
import Card, { CardHeader } from '../../components/ui/Card.jsx'
import { Field, Select, TextInput } from '../../components/ui/Field.jsx'
import Pill from '../../components/ui/Pill.jsx'
import SearchInput from '../../components/ui/SearchInput.jsx'
import StatTile from '../../components/ui/StatTile.jsx'
import SegmentedTabs from '../../components/ui/Tabs.jsx'
import { Empty, ErrorState, Loading } from '../../components/ui/Status.jsx'
import { useToast } from '../../components/ui/Toast.jsx'
import { useAuth } from '../../auth/AuthContext.jsx'
import { api, errorText } from '../../lib/api.js'
import { relativeDate } from '../../lib/dates.js'
import { KNOWLEDGE_STATUS_TONE } from '../../lib/status.js'
import { useApi } from '../../lib/useApi.js'

const CATEGORY_TABS = [{ value: 'all', label: 'All' }, ...CATEGORIES.map((c) => ({ ...c, label: c.value === 'policy' ? 'Policies' : c.value === 'academic' ? 'Academic documents' : c.value === 'advising' ? 'Advising resources' : c.label }))]
const STATUS_TABS = ['All', 'Live', 'Draft', 'Failed', 'Archived']
const categoryLabel = (value) => CATEGORIES.find((c) => c.value === value)?.label ?? value
const audienceLabel = (value) => AUDIENCES.find((a) => a.value === value)?.label ?? value

// Admin knowledge base (spec 39): approved documents the AI advisor answers from.
export default function AdminKnowledge() {
  const { user: me } = useAuth()
  const toast = useToast()
  const [params, setParams] = useSearchParams()
  const category = params.get('category') ?? 'all'
  const status = params.get('status') ?? 'All'
  const [q, setQ] = useState('')
  const [query, setQuery] = useState('')
  const [uploadOpen, setUploadOpen] = useState(false)
  const [syncing, setSyncing] = useState(false)
  const selectedId = Number(params.get('id')) || null

  useEffect(() => {
    const timer = setTimeout(() => setQuery(q.trim()), 300)
    return () => clearTimeout(timer)
  }, [q])

  const search = new URLSearchParams({ category, status, ...(query ? { q: query } : {}) })
  const { data, error, reload } = useApi(`/admin/knowledge?${search}`)

  const update = (changes) => {
    const next = new URLSearchParams(params)
    for (const [key, value] of Object.entries(changes)) {
      if (value == null || value === 'all' || value === 'All') next.delete(key)
      else next.set(key, String(value))
    }
    setParams(next, { replace: true })
  }

  const syncCatalog = async () => {
    setSyncing(true)
    try {
      const result = await api('/admin/knowledge/sync-catalog', { method: 'POST' })
      toast.show({ message: result.changed ? `Catalog synced: ${result.changed} document${result.changed === 1 ? '' : 's'} updated` : 'The catalog is already up to date' })
      reload()
    } catch (err) {
      toast.show({ message: errorText(err) })
    } finally {
      setSyncing(false)
    }
  }

  const uploaded = (doc) => {
    setUploadOpen(false)
    toast.show({ message: doc.status === 'Failed'
      ? `"${doc.title}" couldn't be read: ${doc.error}`
      : `"${doc.title}" indexed: ${doc.passages} passages.${doc.status === 'Live' ? '' : ' Approve it to make it available to the AI advisor.'}` })
    update({ id: doc.id })
    reload()
  }

  const header = (
    <PageHeader title="Knowledge base" subtitle="Approved policies, catalogs and advising resources the AI advisor answers from"
      initials={me?.initials}
      actions={(
        <>
          <Button variant="secondary" onClick={syncCatalog} disabled={syncing}>{syncing ? 'Syncing…' : 'Sync catalog'}</Button>
          <Button onClick={() => setUploadOpen(true)}>Upload document</Button>
        </>
      )} />
  )

  if (error && !data) return <>{header}<ErrorState message={error.message} onRetry={reload} /></>
  if (!data) return <>{header}<Loading label="Loading the knowledge base…" /></>

  const { summary, documents } = data
  const filtered = category !== 'all' || status !== 'All' || query

  return (
    <>
      {header}
      <section aria-label="Summary" className="flex flex-wrap gap-4">
        <StatTile label="Live documents" value={summary.live} />
        <StatTile label="Drafts awaiting approval" value={summary.drafts}
          pill={summary.drafts > 0 ? { tone: 'amber', text: 'Review' } : undefined} warn={summary.drafts > 0} />
        <StatTile label="Passages indexed" value={summary.passages.toLocaleString()} />
        <StatTile label="Last updated" value={summary.lastUpdated ? relativeDate(summary.lastUpdated) : '—'} />
      </section>

      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(320px,2fr)]">
        <div className="flex min-w-0 flex-col gap-4">
          <Card className="gap-3">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <SegmentedTabs label="Filter by category" options={CATEGORY_TABS} value={category} onChange={(value) => update({ category: value, id: null })} />
              <SearchInput label="Search documents" placeholder="Search titles…" value={q} onChange={setQ} />
            </div>
            <SegmentedTabs label="Filter by status" options={STATUS_TABS} value={status} onChange={(value) => update({ status: value, id: null })} />
            {documents.length === 0 ? (
              <Empty>{filtered ? 'No documents match.' : 'No documents yet. Upload a policy, catalog or advising guide to get started.'}</Empty>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-sm">
                  <thead>
                    <tr className="text-left text-xs uppercase tracking-[0.06em] text-muted">
                      <th scope="col" className="py-2.5 pr-4 font-bold">Title</th>
                      <th scope="col" className="py-2.5 pr-4 font-bold">Category</th>
                      <th scope="col" className="hidden py-2.5 pr-4 font-bold md:table-cell">Audience</th>
                      <th scope="col" className="py-2.5 pr-4 font-bold">Status</th>
                      <th scope="col" className="hidden py-2.5 pr-4 font-bold sm:table-cell">Passages</th>
                      <th scope="col" className="hidden py-2.5 font-bold md:table-cell">Updated</th>
                    </tr>
                  </thead>
                  <tbody>
                    {documents.map((doc) => {
                      const active = doc.id === selectedId
                      return (
                        <tr key={doc.id} className={`border-t border-canvas ${active ? 'bg-surface-sunk shadow-[inset_4px_0_0_var(--color-accent)]' : ''}`}>
                          <td className="py-2 pr-4">
                            <button type="button" aria-pressed={active} onClick={() => update({ id: active ? null : doc.id })}
                              className="flex cursor-pointer flex-col items-start gap-0.5 border-0 bg-transparent p-0 text-left text-navy">
                              <span className="font-bold">{doc.title}</span>
                              <span className="text-xs text-muted">{doc.sourceName}{doc.version ? ` · v${doc.version}` : ''}</span>
                            </button>
                          </td>
                          <td className="py-2 pr-4 text-slate">{categoryLabel(doc.category)}</td>
                          <td className="hidden py-2 pr-4 text-slate md:table-cell">{audienceLabel(doc.audience)}</td>
                          <td className="py-2 pr-4"><Pill tone={KNOWLEDGE_STATUS_TONE[doc.status]}>{doc.status}</Pill></td>
                          <td className="hidden py-2 pr-4 text-slate sm:table-cell">{doc.passages}</td>
                          <td className="hidden py-2 text-muted md:table-cell">{relativeDate(doc.updatedAt)}</td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
          <SearchTester />
        </div>
        {selectedId
          ? <KnowledgeDetail key={selectedId} id={selectedId} onChanged={(next) => { if (next === null) update({ id: null }); reload() }} />
          : (
            <Card as="aside" aria-label="Document details">
              <Empty>Select a document to see its details, passages and versions.</Empty>
            </Card>
          )}
      </div>

      <KnowledgeUpload open={uploadOpen} onClose={() => setUploadOpen(false)} onDone={uploaded} />
    </>
  )
}

// "Try a search": checks retrieval as a student or advisor would get it (live documents only).
function SearchTester() {
  const [q, setQ] = useState('')
  const [query, setQuery] = useState('')
  const [audience, setAudience] = useState('student')

  useEffect(() => {
    const timer = setTimeout(() => setQuery(q.trim()), 400)
    return () => clearTimeout(timer)
  }, [q])

  const path = query.length >= 2 ? `/admin/knowledge/search?${new URLSearchParams({ q: query, audience, limit: '5' })}` : null
  const { data, error } = useApi(path)

  return (
    <Card className="gap-3">
      <CardHeader title="Try a search" subtitle="See which passages the AI advisor would get for a question" />
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-[1fr_160px]">
        <Field id="kb-try" label="Question">
          <TextInput id="kb-try" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Ask a question to test retrieval…" />
        </Field>
        <Field id="kb-try-audience" label="Ask as">
          <Select id="kb-try-audience" value={audience} onChange={(e) => setAudience(e.target.value)}>
            <option value="student">Student</option>
            <option value="advisor">Advisor</option>
          </Select>
        </Field>
      </div>
      {!path ? null : error ? <ErrorState message={error.message} /> : !data ? <Loading label="Searching…" /> : data.hits.length === 0 ? (
        <Empty>No approved document matches this question.</Empty>
      ) : (
        <ol className="m-0 flex list-none flex-col gap-2 p-0" aria-label="Search results">
          {data.hits.map((hit, index) => (
            <li key={hit.chunkId} className="rounded-xl border border-line px-3 py-2.5 text-[13px]">
              <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
                <span className="font-semibold">{index + 1}. {hit.title}</span>
                <span className="text-xs text-muted">score {hit.score.toFixed(2)}</span>
              </div>
              <div className="mb-1 text-xs text-muted">
                {hit.heading ?? 'No heading'}{hit.pageNumber != null && ` · page ${hit.pageNumber}`}
              </div>
              {/* The API escapes the passage and adds only <mark> tags. */}
              <p className="m-0 text-slate [&_mark]:rounded [&_mark]:bg-amber/30 [&_mark]:px-0.5 [&_mark]:text-navy"
                dangerouslySetInnerHTML={{ __html: hit.snippet }} />
            </li>
          ))}
        </ol>
      )}
    </Card>
  )
}
