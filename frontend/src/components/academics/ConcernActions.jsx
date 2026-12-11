import { Link } from 'react-router-dom'

export function ConcernActions({ studentId, enrollmentId, cutoff, result }) {
  if (!cutoff || !result || result.status === 'request_error') return null
  const concerns = []
  if (result.status === 'unavailable') concerns.push(['insufficient_data', 'Review incomplete course data'])
  if (result.status === 'scored_research_demo') {
    if (typeof result.evidence?.engagement_change === 'number' && result.evidence.engagement_change < 0)
      concerns.push(['engagement_decline', 'Draft next step for declining activity'])
    if (typeof result.evidence?.overdue_assignments === 'number' && result.evidence.overdue_assignments > 0)
      concerns.push(['missed_submissions', 'Draft next step for missed submissions'])
  }
  if (!concerns.length) return null
  return <div className="mt-4 flex flex-wrap gap-2" aria-label="Follow up on a concern">
    {concerns.map(([kind, label]) => <Link key={kind} className="rounded-lg bg-teal-700 px-4 py-2 text-sm font-semibold text-white"
      to={`/advisor/advisees/${studentId}?${new URLSearchParams({ concern: kind, enrollment: String(enrollmentId), cutoff })}`}>
      {label}
    </Link>)}
  </div>
}
