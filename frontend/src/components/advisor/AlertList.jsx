import { useState } from 'react'
import { Link } from 'react-router-dom'
import Avatar from '../ui/Avatar.jsx'
import Button from '../ui/Button.jsx'
import Dialog from '../ui/Dialog.jsx'
import Notice from '../ui/Notice.jsx'
import Pill, { Chip } from '../ui/Pill.jsx'
import { Field, Select, Textarea } from '../ui/Field.jsx'
import { useToast } from '../ui/Toast.jsx'
import { useAuth } from '../../auth/AuthContext.jsx'
import { api, errorText } from '../../lib/api.js'
import { relativeDate } from '../../lib/dates.js'
import { RISK_TONE } from '../../lib/status.js'

const MAX_NOTE = 500
const RESOLUTIONS = [
  ['talked', 'Talked with the student'],
  ['data_wrong', 'Data was wrong'],
  ['other', 'Other'],
]

function stateLine(alert) {
  if (alert.status === 'resolved') return `Resolved ${relativeDate(alert.resolvedAt)} · ${alert.resolutionLabel ?? 'Resolved'}`
  if (alert.status === 'acknowledged') return `Acknowledged ${relativeDate(alert.acknowledgedAt)}`
  return alert.escalatedAt ? `Raised to High ${relativeDate(alert.escalatedAt)}` : `New · ${relativeDate(alert.createdAt)}`
}

// Early alerts (spec 41) with Acknowledge (optional private note) and Resolve. `onChange(alert)` gets the updated
// row from the API; `showStudent` adds the student's name and an Open record link (dashboard).
export default function AlertList({ alerts, onChange, showStudent = false }) {
  const [dialog, setDialog] = useState(null) // { kind: 'acknowledge' | 'resolve', alert }
  const [note, setNote] = useState('')
  const [resolution, setResolution] = useState('talked')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState(null)
  const { refreshBadges } = useAuth()
  const toast = useToast()

  const open = (kind, alert) => {
    setDialog({ kind, alert })
    setNote('')
    setResolution('talked')
    setError(null)
  }
  const close = () => { if (!saving) setDialog(null) }

  const submit = async () => {
    const { kind, alert } = dialog
    setSaving(true)
    setError(null)
    try {
      const body = kind === 'acknowledge' ? { note: note.trim() || null } : { resolution }
      const updated = await api(`/advisor/alerts/${alert.id}/${kind}`, { method: 'POST', body })
      onChange?.(updated)
      refreshBadges()
      toast.show({ message: kind === 'acknowledge' ? 'Alert acknowledged.' : 'Alert resolved.' })
      setDialog(null)
    } catch (err) {
      setError(errorText(err))
    } finally {
      setSaving(false)
    }
  }

  return (
    <>
      <ul className="m-0 flex list-none flex-col p-0">
        {alerts.map((alert) => {
          const closed = alert.status === 'resolved'
          return (
            <li key={alert.id} className={`flex flex-wrap items-center gap-3 border-t border-canvas py-3 ${closed ? 'opacity-60' : ''}`}>
              {showStudent && <Avatar name={alert.studentName} initials={alert.initials} size="sm" />}
              <div className="flex min-w-[220px] flex-1 flex-col gap-1">
                {showStudent && (
                  <Link to={`/advisor/advisees/${alert.studentId}`} className="text-sm font-bold text-navy">{alert.studentName}</Link>
                )}
                <span className="text-sm">{alert.message}</span>
                <span className="flex flex-wrap items-center gap-2 text-xs text-muted">
                  {alert.course && <Chip tone="gray">{alert.course.code}</Chip>}
                  <span>{alert.label} · {stateLine(alert)}</span>
                </span>
              </div>
              <Pill tone={closed ? 'gray' : RISK_TONE[alert.level]}>{alert.level}</Pill>
              {!closed && (
                <div className="flex gap-2">
                  {alert.status === 'open' && (
                    <Button variant="secondary" size="sm" onClick={() => open('acknowledge', alert)}>Acknowledge</Button>
                  )}
                  <Button variant="secondary" size="sm" onClick={() => open('resolve', alert)}>Resolve</Button>
                </div>
              )}
            </li>
          )
        })}
      </ul>

      <Dialog open={dialog !== null} onClose={close}
        title={dialog?.kind === 'resolve' ? 'Resolve alert' : 'Acknowledge alert'}
        actions={(
          <>
            <Button variant="secondary" onClick={close} disabled={saving}>Cancel</Button>
            <Button onClick={submit} disabled={saving}>
              {saving ? 'Saving…' : dialog?.kind === 'resolve' ? 'Resolve' : 'Acknowledge'}
            </Button>
          </>
        )}>
        {dialog && <p className="m-0 text-sm">{dialog.alert.message}</p>}
        {dialog?.kind === 'acknowledge' && (
          <Field id="alert-note" label="Private note (optional)" hint="Saved on the student record. Students never see it.">
            <Textarea id="alert-note" rows={3} maxLength={MAX_NOTE} value={note} onChange={(e) => setNote(e.target.value)} />
          </Field>
        )}
        {dialog?.kind === 'resolve' && (
          <Field id="alert-resolution" label="Reason">
            <Select id="alert-resolution" value={resolution} onChange={(e) => setResolution(e.target.value)}>
              {RESOLUTIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </Select>
          </Field>
        )}
        {error && <Notice tone="pink">{error}</Notice>}
      </Dialog>
    </>
  )
}
