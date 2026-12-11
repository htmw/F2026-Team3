import Card, { CardHeader } from '../ui/Card.jsx'
import Button from '../ui/Button.jsx'
import Pill from '../ui/Pill.jsx'
import Notice from '../ui/Notice.jsx'
import { Empty } from '../ui/Status.jsx'
import { useApi } from '../../lib/useApi.js'
import { SUPPORT_STATUS } from '../../lib/support.js'

export default function StudentSupport() {
  const { data, error, loading, reload } = useApi('/students/me/interventions')
  return (
    <Card as="section" aria-label="Support from your advisor" className="gap-4">
      <CardHeader title="Support from your advisor"
        subtitle="The next steps you and your advisor are working on. Your advisor records progress as you follow up."
        action={<Button variant="secondary" size="sm" onClick={reload} disabled={loading}>Refresh</Button>} />
      {error ? (
        <Notice tone="pink" role="alert">We couldn’t load your support actions. Please try Refresh.</Notice>
      ) : loading ? (
        <p role="status" className="m-0 text-sm text-muted">Loading your support actions…</p>
      ) : data?.interventions.length ? (
        <ul className="m-0 flex list-none flex-col p-0">
          {data.interventions.map((item) => {
            const status = SUPPORT_STATUS[item.status]
            return (
              <li key={item.id} className="flex flex-col gap-2 border-t border-canvas py-3 first:border-t-0">
                <div className="flex items-start justify-between gap-3">
                  <h3 className="m-0 text-sm font-semibold text-navy">{item.title}</h3>
                  <Pill tone={status?.tone ?? 'gray'}>{status?.label ?? 'Status unavailable'}</Pill>
                </div>
                {item.description && <p className="m-0 whitespace-pre-wrap text-sm leading-relaxed text-muted">{item.description}</p>}
                {item.outcome && <p className="m-0 whitespace-pre-wrap text-sm text-muted"><strong>Outcome:</strong> {item.outcome}</p>}
                {item.dueDate && <span className="text-xs text-muted">Due {item.dueDate}</span>}
              </li>
            )
          })}
        </ul>
      ) : <Empty>No support actions have been assigned. You can still contact your advisor whenever you need help.</Empty>}
      <div><Button to="/student/messages" variant="secondary" size="sm">Message your advisor</Button></div>
    </Card>
  )
}
