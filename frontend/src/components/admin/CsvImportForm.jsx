import { useId, useState } from 'react'
import Button from '../ui/Button.jsx'
import { Field, Select } from '../ui/Field.jsx'
import Notice from '../ui/Notice.jsx'
import { api, errorText } from '../../lib/api.js'

// Header row each import type expects (services/imports.HEADERS).
const TYPES = {
  schedules: { label: 'Assessment schedules', header: 'offering_id,assessment_id,label,kind,version,due_at,max_score,known_at' },
  activity: { label: 'LMS activity', header: 'enrollment_id,source_event_id,occurred_at,known_at,count,event_type' },
  coverage: { label: 'Source coverage', header: 'enrollment_id,source,starts_at,through_at,known_at,complete,evidence_reference' },
  submissions: { label: 'Assessment submissions', header: 'enrollment_id,assessment_id,version,submitted_at,known_at,grade_available_at,score,status,is_banked' },
  courses: { label: 'Courses', header: 'code,name,credits,type,description' },
  enrollments: { label: 'Enrollments', header: 'student_email,course_code,term,status' },
  grades: {
    label: 'Grades',
    header: 'student_email,course_code,term,grade,grade_points — or …,component,weight,score',
  },
  attendance: { label: 'Attendance', header: 'student_email,course_code,term,sessions_held,absences' }, // spec 41
}
const MAX_BYTES = 1024 * 1024
const SHOWN_SKIPS = 5

// CSV data import (spec 35): type, file, Upload. Reports the import and the skipped lines, then calls onDone().
export default function CsvImportForm({ onDone }) {
  const id = useId()
  const [type, setType] = useState('grades')
  const [file, setFile] = useState(null)
  const [sheet, setSheet] = useState('')
  const [coverageConfirmed, setCoverageConfirmed] = useState(false)
  const isSource = ['submissions', 'activity', 'coverage', 'schedules'].includes(type)
  const isExcel = file?.name.toLowerCase().endsWith('.xlsx')
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState(null)
  const [error, setError] = useState(null)

  const upload = async (event) => {
    event.preventDefault()
    setError(null)
    setResult(null)
    if (type === 'coverage' && !coverageConfirmed) return setError('Review the source coverage and confirm it before uploading.')
    if (!file) return setError('Choose a CSV or Excel (.xlsx) file.')
    if (!/\.(csv|xlsx)$/i.test(file.name)) return setError('Choose a .csv or .xlsx file.')
    if (file.size > MAX_BYTES) return setError('The file is larger than 1 MB.')
    setBusy(true)
    try {
      const params = new URLSearchParams({ format: isExcel ? 'xlsx' : 'csv' })
      if (!isSource) params.set('type', type)
      if (type === 'coverage') params.set('confirmed', 'true')
      if (isExcel && sheet.trim()) params.set('sheet', sheet.trim())
      setResult(await api(`/admin/imports${isSource ? '/' + type : ''}?${params}`, {
        method: 'POST', body: isExcel ? await file.arrayBuffer() : await file.text(),
        contentType: isExcel ? 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' : 'text/csv',
      }))
      onDone?.()
    } catch (err) {
      setError(errorText(err))
    } finally {
      setBusy(false)
    }
  }

  const skipped = result?.skipped ?? []
  return (
    <form onSubmit={upload} noValidate className="flex flex-col gap-3">
      <Field id={`${id}-type`} label="File type" hint={`Header: ${TYPES[type].header.replaceAll(',', ', ')}`}>
        <Select id={`${id}-type`} value={type} disabled={busy} onChange={(e) => { setType(e.target.value); setResult(null); setError(null); setCoverageConfirmed(false) }}>
          {Object.entries(TYPES).map(([value, t]) => <option key={value} value={value}>{t.label}</option>)}
        </Select>
      </Field>
      <Field id={`${id}-file`} label="CSV or Excel file" hint="Use the headers above in the first row. Maximum file size: 1 MB.">
        <input id={`${id}-file`} type="file" disabled={busy} accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
          onChange={(e) => { setFile(e.target.files?.[0] ?? null); setResult(null); setError(null); setSheet(''); setCoverageConfirmed(false) }}
          className="text-sm file:mr-3 file:cursor-pointer file:rounded-lg file:border file:border-line file:bg-surface file:px-3 file:py-2 file:text-sm file:font-semibold file:text-navy" />
      </Field>
      {type === 'schedules' && <p className="m-0 text-sm text-muted">Use an existing offering ID. Leave assessment_id blank for a new assessment; use the returned ID for submissions. Deadline or maximum-score changes need a later version. This upload does not mark the schedule complete.</p>}
      {type === 'submissions' && <p className="m-0 text-sm text-muted">Use existing enrollment and assessment IDs with timezone-aware timestamps. Identical versions stay unchanged; corrections need a new version. This upload does not mark the feed complete.</p>}
      {type === 'activity' && <p className="m-0 text-sm text-muted">Use unique event IDs and synthetic_resource_interaction counts. This upload does not mark activity coverage complete.</p>}
      {type === 'coverage' && <label className="flex items-start gap-2 text-sm text-slate">
        <input type="checkbox" checked={coverageConfirmed} disabled={busy} onChange={(e) => setCoverageConfirmed(e.target.checked)} />
        <span>I checked the source references and coverage periods. Complete means the source has no unresolved gaps or skipped records in that period; an uploaded file alone does not prove this.</span>
      </label>}
      {isExcel && <Field id={`${id}-sheet`} label="Worksheet name" hint="Leave blank for a workbook with one sheet. Otherwise, enter the exact sheet name. Use values rather than formulas.">
        <input id={`${id}-sheet`} value={sheet} disabled={busy} maxLength={31} onChange={(e) => { setSheet(e.target.value); setCoverageConfirmed(false) }}
          className="rounded-lg border border-line bg-surface px-3 py-2 text-sm text-navy" />
      </Field>}
      {error && <Notice tone="pink" role="status">{error}</Notice>}
      {result && (
        <Notice tone={skipped.length ? 'amber' : 'teal'} role="status">
          <span className="flex flex-col gap-1">
            <span>{result.message}{skipped.length ? ` · ${skipped.length} row${skipped.length === 1 ? '' : 's'} skipped` : ''}</span>
            {skipped.slice(0, SHOWN_SKIPS).map((s) => <span key={s.line} className="text-[13px]">Line {s.line}: {s.reason}</span>)}
            {skipped.length > SHOWN_SKIPS && <span className="text-[13px]">…and {skipped.length - SHOWN_SKIPS} more</span>}
          </span>
        </Notice>
      )}
      {result?.assessments?.length > 0 && <details className="text-sm text-slate">
        <summary>Assessment IDs for submission files ({result.assessments.length})</summary>
        <ul className="mt-2 list-disc pl-5">{result.assessments.map((a) => <li key={`${a.line}-${a.assessmentId}-${a.version}`}>Row {a.line}: {a.label}; assessment {a.assessmentId}, offering {a.offeringId}, version {a.version}</li>)}</ul>
      </details>}
      <div><Button type="submit" disabled={busy || (type === 'coverage' && !coverageConfirmed)}>{busy ? 'Uploading…' : 'Upload'}</Button></div>
    </form>
  )
}
