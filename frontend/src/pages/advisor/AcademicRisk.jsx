import { useEffect, useState } from 'react'
import { CourseReviewSummary } from '../../components/academics/CourseReviewSummary.jsx'
import { ConcernActions } from '../../components/academics/ConcernActions.jsx'
import {
  DEFAULT_CUTOFF,
  assessEnrollments,
  requestJSON,
} from '../../research/api.js'

const card = 'rounded-2xl bg-white p-6 shadow-sm border border-slate-200'

export default function AcademicRisk() {
  const [students, setStudents] = useState([])
  const [studentId, setStudentId] = useState('')
  const [summary, setSummary] = useState(null)
  const [cutoff, setCutoff] = useState(DEFAULT_CUTOFF)
  const [reload, setReload] = useState(0)
  const [results, setResults] = useState({})
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    const controller = new AbortController()

    setError('')

    requestJSON('/students', { signal: controller.signal })
      .then((data) => setStudents(data.students))
      .catch((err) => {
        if (err.name !== 'AbortError') {
          setError(err.message)
        }
      })

    return () => controller.abort()
  }, [reload])

  useEffect(() => {
    setSummary(null)
    setResults({})

    if (!studentId) return

    const controller = new AbortController()

    setError('')

    requestJSON(`/students/${studentId}/insights`, {
      signal: controller.signal,
    })
      .then(setSummary)
      .catch((err) => {
        if (err.name !== 'AbortError') {
          setError(err.message)
        }
      })

    return () => controller.abort()
  }, [studentId])

  async function assess() {
    setBusy(true)
    setError('')
    setResults({})

    try {
      const response = await assessEnrollments(
        summary.active_enrollments,
        cutoff
      )

      setResults(response)
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <header>
        <h1 className="mt-2 text-3xl font-bold">
          Course review
        </h1>

        <p className="mt-2 text-slate-600">
          Understand what is happening in a course and choose a next step with your student.
        </p>
      </header>

      <aside className="rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950">
        Demo data is used here. Assessments support advisor judgment and do not confirm a student outcome.
      </aside>

      <section className={card}>
        <div className="flex flex-wrap items-end gap-4">
          <label className="flex min-w-64 flex-col gap-2 font-medium">
            Student

            <select
              aria-label="Student"
              disabled={busy}
              value={studentId}
              onChange={(event) => setStudentId(event.target.value)}
              className="rounded-lg border border-slate-300 bg-white p-3"
            >
              <option value="">
                Select a student
              </option>

              {students.map((student) => (
                <option
                  key={student.student_id}
                  value={student.student_id}
                >
                  {student.name} · {student.student_id}
                </option>
              ))}
            </select>
          </label>

          <label className="flex flex-col gap-2 font-medium">
            Review date

            <input
              aria-label="Review date"
              type="date"
              disabled={busy}
              value={cutoff}
              onChange={(event) => {
                setCutoff(event.target.value)
                setResults({})
              }}
              className="rounded-lg border border-slate-300 p-3"
            />
          </label>

          <button
            disabled={
              busy ||
              !summary?.active_enrollments.length ||
              !cutoff
            }
            onClick={assess}
            className="rounded-lg bg-slate-900 px-5 py-3 font-semibold text-white disabled:opacity-40"
          >
            {busy ? 'Assessing…' : 'Assess active courses'}
          </button>
        </div>

        <p className="mt-3 text-xs text-slate-500">
          Uses records available by the end of the selected day (UTC).
        </p>
      </section>

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-red-300 bg-red-50 p-4 text-red-900"
        >
          {error}

          {!students.length && (
            <button
              className="ml-4 underline"
              onClick={() => setReload((value) => value + 1)}
            >
              Retry loading students
            </button>
          )}
        </div>
      )}

      {summary && (
        <>
          <section className={card}>
            <h2 className="text-xl font-bold">
              {summary.name}
            </h2>

            <div className="mt-4 grid grid-cols-2 gap-4 sm:grid-cols-4">
              {[
                [
                  'Recorded GPA',
                  summary.recorded_gpa ?? 'Not recorded',
                ],
                [
                  'Completed credits',
                  summary.completed_credits,
                ],
                [
                  'Failed courses',
                  summary.failed_courses.length,
                ],
                [
                  'Withdrawn courses',
                  summary.withdrawn_courses.length,
                ],
              ].map(([label, value]) => (
                <div key={label}>
                  <p className="text-sm text-slate-500">
                    {label}
                  </p>

                  <strong>
                    {value}
                  </strong>
                </div>
              ))}
            </div>

            <p className="mt-4 text-xs text-slate-500">
              Current academic record. The course review uses the date selected above.
            </p>
          </section>

          <section
            className="flex flex-col gap-4"
            aria-live="polite"
          >
            <h2 className="text-xl font-bold">
              Current courses ({summary.active_enrollments.length})
            </h2>

            {!summary.active_enrollments.length && (
              <p>
                No current courses are recorded.
              </p>
            )}

            {summary.active_enrollments.map((enrollment) => {
              const result = results[enrollment.enrollment_id]

              return (
                <article
                  key={enrollment.enrollment_id}
                  className={card}
                >
                  <div className="flex flex-wrap items-start justify-between gap-4">
                    <div>
                      <h3 className="text-lg font-bold">
                        {enrollment.course_code}
                      </h3>

                      <p className="text-sm text-slate-500">
                        {enrollment.term}
                      </p>
                    </div>

                  </div>

                  <CourseReviewSummary result={result} />
                  {result && <ConcernActions studentId={studentId} enrollmentId={enrollment.enrollment_id} cutoff={result.cutoff} result={result} />}
                  {result && (
                    <>
                      {Array.isArray(result.recommendations) &&
                        result.recommendations.length > 0 && (
                          <section className="mt-5">
                            <h4 className="text-sm font-bold text-slate-900">
                              What to discuss
                            </h4>

                            <div className="mt-3 flex flex-col gap-3">
                              {result.recommendations.map(
                                (recommendation, index) => (
                                  <div
                                    key={`${recommendation.source_feature}-${index}`}
                                    className="rounded-xl border border-slate-200 p-4"
                                  >
                                    <p className="font-semibold">
                                      {recommendation.source_feature === 'advisor_support' ? 'Arrange a check-in' : recommendation.title}
                                    </p>

                                    <p className="mt-1 text-sm text-slate-600">
                                      {recommendation.source_feature === 'advisor_support' ? 'Discuss the student progress and agree on practical next steps together.' : recommendation.detail}
                                    </p>

                                  </div>
                                )
                              )}
                            </div>
                          </section>
                        )}

                    </>
                  )}
                </article>
              )
            })}
          </section>
        </>
      )}
    </>
  )
}