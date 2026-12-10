import { useRef, useState } from 'react'
import Button from '../ui/Button.jsx'
import Dialog from '../ui/Dialog.jsx'
import { Field, Select, TextInput } from '../ui/Field.jsx'
import Notice from '../ui/Notice.jsx'
import { api, errorText } from '../../lib/api.js'

export const CATEGORIES = [
  { value: 'policy', label: 'Policy' },
  { value: 'academic', label: 'Academic document' },
  { value: 'catalog', label: 'Course catalog' },
  { value: 'advising', label: 'Advising resource' },
]
export const AUDIENCES = [
  { value: 'all', label: 'Everyone' },
  { value: 'students', label: 'Students' },
  { value: 'advisors', label: 'Advisors only' },
]
const EXTENSIONS = ['pdf', 'docx', 'md', 'markdown', 'txt', 'html', 'htm']
const MAX_BYTES = 5 * 1024 * 1024
const ACCEPT = '.pdf,.docx,.md,.markdown,.txt,.html,.htm'

// Local YYYY-MM-DD (the date input's format).
const todayISO = () => {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}
const extension = (name) => (name.includes('.') ? name.split('.').pop().toLowerCase() : '')
const baseName = (name) => (name.includes('.') ? name.slice(0, name.lastIndexOf('.')) : name)

// Raw-file upload (spec 39): the body is the file, the metadata goes in X-Knowledge-Meta.
export function uploadKnowledge(path, file, meta) {
  return api(path, {
    method: 'POST', body: file, contentType: 'application/octet-stream',
    headers: { 'X-Filename': encodeURIComponent(file.name), 'X-Knowledge-Meta': encodeURIComponent(JSON.stringify(meta)) },
  })
}

export function checkFile(file) {
  if (!file) return 'Choose a file.'
  if (!EXTENSIONS.includes(extension(file.name))) return 'Upload a PDF, Word (.docx), Markdown, HTML or text file.'
  if (file.size > MAX_BYTES) return 'The document is larger than 5 MB.'
  if (file.size === 0) return 'The file is empty.'
  return null
}

// "Upload document" dialog. `documentId` set → uploads a new version of that document instead.
export default function KnowledgeUpload({ open, onClose, onDone, documentId, documentTitle }) {
  const inputRef = useRef(null)
  const [file, setFile] = useState(null)
  const [meta, setMeta] = useState({ title: '', category: '', audience: 'all', owner: '', sourceUrl: '',
    effectiveFrom: todayISO(), effectiveTo: '', approve: false })
  const [errors, setErrors] = useState({})
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState(null)
  const isVersion = documentId != null

  const set = (key) => (event) => setMeta((m) => ({ ...m, [key]: event.target.type === 'checkbox' ? event.target.checked : event.target.value }))

  const pick = (event) => {
    const next = event.target.files?.[0] ?? null
    setFile(next)
    setFailure(null)
    setErrors((e) => ({ ...e, file: checkFile(next) }))
    if (next && !meta.title) setMeta((m) => ({ ...m, title: baseName(next.name) }))
  }

  const reset = () => {
    setFile(null)
    setErrors({})
    setFailure(null)
    setMeta({ title: '', category: '', audience: 'all', owner: '', sourceUrl: '', effectiveFrom: todayISO(),
      effectiveTo: '', approve: false })
    if (inputRef.current) inputRef.current.value = ''
  }

  const close = () => {
    reset()
    onClose()
  }

  const submit = async (event) => {
    event?.preventDefault()
    const next = { file: checkFile(file) }
    if (!isVersion && !meta.category) next.category = 'Choose a category.'
    if (!isVersion && meta.effectiveTo && meta.effectiveTo < meta.effectiveFrom) next.effectiveTo = 'The end date must be on or after the start date.'
    setErrors(next)
    if (Object.values(next).some(Boolean)) return
    setBusy(true)
    setFailure(null)
    try {
      const body = isVersion ? { approve: meta.approve } : {
        title: meta.title.trim() || baseName(file.name), category: meta.category, audience: meta.audience,
        owner: meta.owner.trim() || null, sourceUrl: meta.sourceUrl.trim() || null,
        effectiveFrom: meta.effectiveFrom || null, effectiveTo: meta.effectiveTo || null, approve: meta.approve,
      }
      const doc = await uploadKnowledge(isVersion ? `/admin/knowledge/${documentId}/versions` : '/admin/knowledge', file, body)
      reset()
      onDone(doc)
    } catch (err) {
      const field = err.details?.[0]?.field
      if (field && field !== 'meta') setErrors((e) => ({ ...e, [field]: err.details[0].message }))
      setFailure(errorText(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog open={open} onClose={close} title={isVersion ? `New version of "${documentTitle}"` : 'Upload document'}
      actions={(
        <>
          <Button variant="secondary" size="sm" onClick={close}>Cancel</Button>
          <Button size="sm" onClick={submit} variant={busy ? 'disabled' : 'primary'} disabled={busy}>
            {busy ? 'Uploading…' : 'Upload'}
          </Button>
        </>
      )}>
      <form onSubmit={submit} className="flex flex-col gap-3" noValidate>
        <Field id="kb-file" label="File" hint="PDF, .docx, .md, .txt or .html, up to 5 MB" error={errors.file}>
          <input ref={inputRef} id="kb-file" type="file" accept={ACCEPT} onChange={pick}
            className="text-sm file:mr-3 file:cursor-pointer file:rounded-lg file:border file:border-line file:bg-surface file:px-3 file:py-2 file:font-semibold" />
        </Field>
        {!isVersion && (
          <>
            <Field id="kb-title" label="Title">
              <TextInput id="kb-title" value={meta.title} onChange={set('title')} maxLength={200} />
            </Field>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <Field id="kb-category" label="Category" error={errors.category}>
                <Select id="kb-category" value={meta.category} onChange={set('category')} required>
                  <option value="">Choose…</option>
                  {CATEGORIES.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
                </Select>
              </Field>
              <Field id="kb-audience" label="Audience">
                <Select id="kb-audience" value={meta.audience} onChange={set('audience')}>
                  {AUDIENCES.map((a) => <option key={a.value} value={a.value}>{a.label}</option>)}
                </Select>
              </Field>
            </div>
            <Field id="kb-owner" label="Owner / department" hint="Optional">
              <TextInput id="kb-owner" value={meta.owner} onChange={set('owner')} maxLength={120} placeholder="Graduate School" />
            </Field>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <Field id="kb-from" label="Effective from" error={errors.effectiveFrom}>
                <TextInput id="kb-from" type="date" value={meta.effectiveFrom} onChange={set('effectiveFrom')} />
              </Field>
              <Field id="kb-to" label="Effective until" hint="Optional" error={errors.effectiveTo}>
                <TextInput id="kb-to" type="date" value={meta.effectiveTo} onChange={set('effectiveTo')} />
              </Field>
            </div>
            <Field id="kb-url" label="Source URL" hint="Optional; shown with citations" error={errors.sourceUrl}>
              <TextInput id="kb-url" type="url" value={meta.sourceUrl} onChange={set('sourceUrl')} placeholder="https://" />
            </Field>
          </>
        )}
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={meta.approve} onChange={set('approve')} className="size-4 accent-[var(--color-accent)]" />
          Approve after upload
        </label>
        {isVersion && !meta.approve && (
          <Notice tone="indigo">A new version goes back to draft. Approve it to make it available to the AI advisor again.</Notice>
        )}
        {failure && <Notice tone="pink" role="alert">{failure}</Notice>}
      </form>
    </Dialog>
  )
}
