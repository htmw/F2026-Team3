// Citations in AI answers (spec 40): the [n] marker inside the text and the chip in the Sources row.
// Both open the source panel for that citation.

function label(citation) {
  const page = citation.pageNumber ? `, page ${citation.pageNumber}` : ''
  return `Source ${citation.n}: ${citation.title}${page}`
}

export function CitationMarker({ citation, onOpen }) {
  return (
    <button type="button" aria-label={label(citation)} title={label(citation)} onClick={() => onOpen(citation)}
      className="mx-0.5 inline-flex min-w-5 cursor-pointer items-center justify-center rounded-md border-0 bg-teal-soft px-1 align-super text-[11px] font-bold leading-4 text-teal-ink hover:bg-teal">
      {citation.n}
    </button>
  )
}

export function CitationChip({ citation, onOpen }) {
  const page = citation.pageNumber ? ` · p. ${citation.pageNumber}` : ''
  return (
    <button type="button" aria-label={label(citation)} onClick={() => onOpen(citation)}
      className="flex max-w-[280px] cursor-pointer items-center gap-1.5 rounded-full border-0 bg-teal-soft px-2.5 py-1 text-xs font-semibold text-teal-ink hover:bg-teal">
      <span className="font-bold">{citation.n}</span>
      <span className="truncate">{citation.title}{page}</span>
    </button>
  )
}

// Splits answer text on [n] markers; only numbers with a citation become buttons.
export function CitedText({ text, citations, onOpen }) {
  if (!citations?.length) return text
  const byN = new Map(citations.map((c) => [c.n, c]))
  return text.split(/(\[\d{1,2}\])/g).map((part, i) => {
    const match = /^\[(\d{1,2})\]$/.exec(part)
    const citation = match && byN.get(Number(match[1]))
    return citation ? <CitationMarker key={i} citation={citation} onOpen={onOpen} /> : part
  })
}
