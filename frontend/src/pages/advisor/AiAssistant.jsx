import { useCallback, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import ChatView from '../../components/ai/ChatView.jsx'
import Card from '../../components/ui/Card.jsx'
import { Field, Select } from '../../components/ui/Field.jsx'
import Notice from '../../components/ui/Notice.jsx'
import Pill from '../../components/ui/Pill.jsx'
import { useApi } from '../../lib/useApi.js'

const TEXTS = {
  inputLabel: 'Ask the AI assistant a question',
  placeholder: 'Ask about policies, advising procedures or the selected advisee…',
  disclaimer: 'Acadmate can make mistakes. Check important answers against the cited documents.',
  newHint: 'Ask about university policies, advising procedures or one of your advisees',
  empty: 'Ask about policies and advising procedures. Pick an advisee on the right to also ask about their progress, courses and schedule.',
  disabled: <Notice tone="amber">The AI assistant is turned off for advisors. An administrator can turn it on in AI settings.</Notice>,
}

function ContextPanel({ context, advisees, studentId, setStudentId, active }) {
  const locked = active != null
  const subjectId = locked ? active.studentId : studentId
  const subject = advisees.find((a) => a.studentId === subjectId)
  return (
    <div className="flex min-w-0 flex-[1_1_240px] flex-col gap-4 self-start">
      <Card className="gap-3 p-5">
        <h2 className="m-0 text-base font-bold">About an advisee</h2>
        {locked ? (
          <p className="m-0 text-sm">{subject ? <>This conversation is about <strong>{subject.fullName}</strong>.</> : 'This conversation isn’t about an advisee.'}</p>
        ) : (
          <Field id="ai-advisee" label="Advisee for the next conversation" hint="Optional. Answers then use their records.">
            <Select id="ai-advisee" value={studentId ?? ''} onChange={(event) => setStudentId(event.target.value ? Number(event.target.value) : null)}>
              <option value="">No advisee: policies and procedures only</option>
              {advisees.map((a) => <option key={a.studentId} value={a.studentId}>{a.fullName}{a.program ? ` · ${a.program}` : ''}</option>)}
            </Select>
          </Field>
        )}
        {subject && (
          <div className="flex flex-wrap items-center gap-2">
            <Pill tone={subject.risk === 'High' ? 'pink' : subject.risk === 'Medium' ? 'amber' : 'teal'}>{subject.status}</Pill>
            <Link to={`/advisor/advisees/${subject.studentId}`} className="text-[13px] font-semibold">Open record</Link>
          </div>
        )}
      </Card>
      <Card className="gap-3 p-5">
        <h2 className="m-0 text-base font-bold">What Acadmate is using</h2>
        <dl className="m-0 flex flex-col gap-2.5">
          <div className="flex flex-col gap-0.5">
            <dt className="text-xs font-semibold text-muted">Data sources</dt>
            <dd className="m-0 text-sm">{context.sources.join(', ') || 'None'}{subject ? ` · ${subject.name}'s records` : ''}</dd>
          </div>
          {context.knowledge.on && (
            <div className="flex flex-col gap-0.5">
              <dt className="text-xs font-semibold text-muted">University documents</dt>
              <dd className="m-0 text-sm">{context.knowledge.documents ? `${context.knowledge.documents} approved documents available for citations` : 'No approved documents available'}</dd>
            </div>
          )}
          <div className="flex flex-col gap-0.5">
            <dt className="text-xs font-semibold text-muted">Answers</dt>
            <dd className="m-0 text-sm">{context.engine === 'Rules' ? 'Rule-based academic guidance' : `${context.engine} (AI) with approved sources when available`}</dd>
          </div>
        </dl>
      </Card>
    </div>
  )
}

// The advisors' AI assistant (spec 40): policies and procedures from the knowledge base, plus one advisee's records
// when a conversation is about them. ?studentId= (from the student record) preselects the advisee.
export default function AdvisorAiAssistant() {
  const [params] = useSearchParams()
  const advisees = useApi('/advisor/advisees')
  const [studentId, setStudentId] = useState(() => (params.get('studentId') ? Number(params.get('studentId')) : null))
  const rows = useMemo(() => advisees.data?.rows ?? [], [advisees.data])
  const nameOf = useCallback((thread) => rows.find((a) => a.studentId === thread.studentId)?.name, [rows])
  const body = useMemo(() => (studentId ? { studentId } : {}), [studentId])

  return (
    <ChatView basePath="/advisor/ai" title="AI assistant" texts={TEXTS} newThreadBody={body} describeThread={nameOf}
      subtitle="Answers come from approved university documents and, when you pick one, your advisee's records."
      aside={(context, active) => (
        <ContextPanel context={context} advisees={rows} studentId={studentId} setStudentId={setStudentId} active={active} />
      )} />
  )
}
