import { Link, useLocation } from 'react-router-dom'
import ChatView from '../../components/ai/ChatView.jsx'
import Button from '../../components/ui/Button.jsx'
import Card from '../../components/ui/Card.jsx'
import Notice from '../../components/ui/Notice.jsx'
import { shortDay } from '../../lib/dates.js'

function ContextPanel({ context }) {
  const rows = [
    ['Program', context.program],
    ['Progress', context.progress],
    ['Goal', context.goal],
    ['Preferences', context.preferences.join(' · ') || 'None set'],
    ['Data sources', context.sources.join(', ') || 'None — all turned off'],
    ['Answers', context.engine === 'Rules' ? 'Rule-based, from your records' : `${context.engine} (AI), checked against your records`],
  ]
  if (context.knowledge?.on) rows.push(['University documents', context.knowledge.documents ? `${context.knowledge.documents} approved documents available for citations` : 'No approved documents available'])
  return (
    <div className="flex min-w-0 flex-[1_1_240px] flex-col gap-4 self-start">
      <Card className="gap-3 p-5">
        <h2 className="m-0 text-base font-bold">What Acadmate is using</h2>
        <dl className="m-0 flex flex-col gap-2.5">
          {rows.map(([label, value]) => (
            <div key={label} className="flex flex-col gap-0.5">
              <dt className="text-xs font-semibold text-muted">{label}</dt>
              <dd className="m-0 text-sm">{value}</dd>
            </div>
          ))}
        </dl>
        <Link to="/student/settings" className="text-[13px] font-semibold">Change what Acadmate can use</Link>
      </Card>
      <Card dark className="gap-3 p-5">
        <h2 className="m-0 text-base font-bold text-white">Need a human advisor?</h2>
        <p className="m-0 text-sm leading-relaxed text-fog">
          {context.advisor ? `${context.advisor.name} can review your plan and sign off on it.` : 'Your advisor can review your plan and sign off on it.'}
        </p>
        {context.nextMeeting && (
          <span className="text-[13px] text-fog">
            Next meeting · <strong className="text-white">{shortDay(context.nextMeeting.date, { weekday: true })} · {context.nextMeeting.time}</strong>
          </span>
        )}
        <div className="flex flex-wrap items-center gap-3">
          <Button to="/student/book-meeting" variant="sun" size="sm">Book a meeting</Button>
          <Link to="/student/messages" className="text-[13px] font-semibold text-teal-bright">Message advisor</Link>
        </div>
      </Card>
    </div>
  )
}

const TEXTS = {
  inputLabel: 'Ask the AI advisor a question',
  placeholder: 'Ask about courses, prerequisites, policies or your graduation date…',
  disclaimer: 'Acadmate can make mistakes. Plans stay suggestions until your advisor approves them.',
  newHint: 'Ask anything about your degree, plan, schedule or university policies',
  empty: "Ask about your progress, next semester's plan, electives, prerequisites, your schedule or university policies. Pick a starter question below or type your own.",
  disabled: (
    <Notice tone="amber">
      The AI advisor is currently turned off for your school. Book a meeting with your advisor instead.{' '}
      <Link to="/student/book-meeting" className="font-bold">Book a meeting</Link>
    </Notice>
  ),
}

export default function StudentAiAdvisor() {
  const location = useLocation()
  return (
    <ChatView basePath="/students/me/ai" title="AI advisor" texts={TEXTS} initialDraft={location.state?.question ?? ''}
      subtitle="Answers use your degree audit, the course catalog and approved university documents. Your advisor approves final plans."
      aside={(context) => <ContextPanel context={context} />} />
  )
}
