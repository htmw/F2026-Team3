export function CourseReviewSummary({ result }) {
  if (!result) return <p className="mt-3 text-sm text-slate-600">Select Assess active courses to review the available course records.</p>
  if (result.status === 'request_error') return <p role="alert" className="mt-3 text-sm text-red-800">We could not review this course. Try the assessment again.</p>
  if (result.status !== 'scored_research_demo') return <p className="mt-3 text-sm text-slate-600">There is not enough observed course data to provide an assessment. Check the available records before deciding on a next step.</p>
  const evidence = result.evidence ?? {}
  const decline = Number.isFinite(evidence.engagement_change) && evidence.engagement_change < 0
  const overdue = Number.isFinite(evidence.overdue_assignments) && evidence.overdue_assignments > 0
  let summary = decline && overdue
    ? 'Recorded course activity is lower than in the previous week, and some work is overdue.'
    : decline ? 'Recorded course activity is lower than in the previous week.'
    : overdue ? 'Some coursework is overdue in the available records.'
    : 'The available records do not show declining activity or overdue coursework.'
  return <p className="mt-3 text-sm leading-relaxed text-slate-700">{summary} {decline || overdue
    ? 'Discuss what may be getting in the way and agree on a manageable next step together.'
    : 'Use this as a starting point for a check-in; it does not establish that the student is doing well.'} These observations relate to the selected review date.</p>
}
