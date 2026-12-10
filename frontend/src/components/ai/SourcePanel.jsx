import { useEffect, useState } from 'react'
import { api } from '../../lib/api.js'
import Button from '../ui/Button.jsx'
import Dialog from '../ui/Dialog.jsx'
import Notice from '../ui/Notice.jsx'
import Pill from '../ui/Pill.jsx'

const CATEGORY = { policy: 'Policy', academic: 'Academic', catalog: 'Catalog', advising: 'Advising' }

// Marks the saved quote inside the live passage; falls back to the passage alone.
function Passage({ content, quote }) {
  const start = quote ? content.indexOf(quote.slice(0, 120)) : -1
  if (start < 0) return <p className="m-0 whitespace-pre-wrap text-sm leading-[1.6] text-navy">{content}</p>
  const end = Math.min(content.length, start + quote.length)
  return (
    <p className="m-0 whitespace-pre-wrap text-sm leading-[1.6] text-navy">
      {content.slice(0, start)}<mark className="rounded bg-amber-soft px-0.5 text-navy">{content.slice(start, end)}</mark>{content.slice(end)}
    </p>
  )
}

// The cited passage of an AI answer (spec 40). Loads the live passage; when it's gone (archived, expired or not
// visible to this role) it shows the quote saved with the answer.
export default function SourcePanel({ citation, onClose }) {
  const [state, setState] = useState({ loading: true })

  useEffect(() => {
    if (!citation) return undefined
    const controller = new AbortController()
    setState({ loading: true })
    api(`/knowledge/passages/${citation.chunkId}`, { signal: controller.signal })
      .then((passage) => setState({ passage }))
      .catch((err) => { if (err.name !== 'AbortError') setState({ gone: true }) })
    return () => controller.abort()
  }, [citation])

  if (!citation) return null
  const { passage, gone, loading } = state
  const outdated = citation.outdated || (passage && citation.version && passage.currentVersion > citation.version)
  const advisorOnly = (passage?.audience ?? citation.audience) === 'advisors'
  return (
    <Dialog open onClose={onClose} title={citation.title}
      actions={(
        <>
          {citation.sourceUrl && <Button variant="secondary" href={citation.sourceUrl} target="_blank" rel="noreferrer">Open original</Button>}
          <Button onClick={onClose}>Close</Button>
        </>
      )}>
      <div className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
          <Pill tone="indigo">{CATEGORY[citation.category] ?? citation.category}</Pill>
          {advisorOnly && <Pill tone="amber">Advisor only</Pill>}
          {citation.pageNumber && <span>Page {citation.pageNumber}</span>}
          {citation.version && <span>Version {citation.version}</span>}
          {citation.effectiveFrom && <span>Effective {citation.effectiveFrom}</span>}
        </div>
        {citation.heading && <p className="m-0 text-[13px] font-semibold text-slate">{citation.heading}</p>}
        {outdated && <Notice tone="amber">This document has been updated since the answer was written.</Notice>}
        {gone && <Notice tone="indigo">This passage is no longer in the knowledge base. This is the text the answer used.</Notice>}
        {loading && <p className="m-0 text-sm text-muted">Loading the passage…</p>}
        {passage && <Passage content={passage.content} quote={citation.quote} />}
        {gone && <p className="m-0 whitespace-pre-wrap text-sm leading-[1.6] text-navy">{citation.quote}</p>}
      </div>
    </Dialog>
  )
}
