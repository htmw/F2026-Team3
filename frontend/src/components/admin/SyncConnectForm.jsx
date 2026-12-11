import { useId, useState } from 'react'
import Button from '../ui/Button.jsx'
import { Field, Select, TextInput } from '../ui/Field.jsx'
import Notice from '../ui/Notice.jsx'
import { api, errorText } from '../../lib/api.js'

const PROVIDERS = {
  sis: [['oneroster', 'OneRoster 1.1 (REST)'], ['demo', 'Demo data']],
  lms: [['canvas', 'Canvas'], ['demo', 'Demo data']],
}
const SCHEDULES = [['hourly', 'Every hour'], ['daily', 'Daily at 06:00'], ['manual', 'Manual only']]

// SIS / LMS connection (spec 41 Phase B). "Test and connect" checks the provider with these settings first; a
// failure shows the provider's message and nothing is saved. Secrets are never returned: when one is saved, leaving
// the field blank keeps it.
export default function SyncConnectForm({ row, onConnected, onCancel }) {
  const id = useId()
  const saved = row.syncConfig
  const [form, setForm] = useState({
    provider: saved?.provider ?? PROVIDERS[row.id][0][0], baseUrl: saved?.baseUrl ?? '', token: '', accountId: '',
    tokenUrl: '', clientId: '', clientSecret: '', finalCategory: '', schedule: saved?.schedule ?? 'daily',
  })
  const [errors, setErrors] = useState({})
  const [failure, setFailure] = useState(null)
  const [busy, setBusy] = useState(false)
  const set = (key) => (event) => setForm((f) => ({ ...f, [key]: event.target.value }))
  const keepsSecret = saved?.tokenSet && saved.provider === form.provider
  const secretHint = keepsSecret ? 'Saved. Leave blank to keep it.' : undefined

  const submit = async (event) => {
    event.preventDefault()
    const found = {}
    const url = /^https?:\/\/\S+$/
    if (form.provider !== 'demo' && !url.test(form.baseUrl.trim())) found.baseUrl = 'Enter the address, starting with https://.'
    if (form.provider === 'canvas' && !form.token && !keepsSecret) found.token = 'Enter an access token.'
    if (form.provider === 'oneroster') {
      if (!url.test(form.tokenUrl.trim())) found.tokenUrl = 'Enter the token URL, starting with https://.'
      if (!form.clientId.trim()) found.clientId = 'Enter the client ID.'
      if (!form.clientSecret && !keepsSecret) found.clientSecret = 'Enter the client secret.'
    }
    setErrors(found)
    setFailure(null)
    if (Object.keys(found).length) return

    const body = { provider: form.provider, schedule: form.schedule }
    if (form.provider === 'canvas') Object.assign(body, { baseUrl: form.baseUrl.trim(), token: form.token || undefined, accountId: form.accountId.trim() || undefined })
    if (form.provider === 'oneroster') {
      Object.assign(body, {
        baseUrl: form.baseUrl.trim(), tokenUrl: form.tokenUrl.trim(), clientId: form.clientId.trim(),
        clientSecret: form.clientSecret || undefined, finalCategory: form.finalCategory.trim() || undefined,
      })
    }
    setBusy(true)
    try {
      onConnected(await api(`/admin/integrations/${row.id}/connect`, { method: 'POST', body }))
    } catch (err) {
      const fields = (err.details ?? []).filter((d) => d.field && d.field in form)
      if (err.status === 422 && fields.length) setErrors(Object.fromEntries(fields.map((d) => [d.field, d.message])))
      else setFailure(errorText(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit} noValidate className="flex flex-col gap-3">
      <Field id={`${id}-provider`} label="Provider">
        <Select id={`${id}-provider`} value={form.provider} onChange={set('provider')}>
          {PROVIDERS[row.id].map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </Select>
      </Field>

      {form.provider === 'demo' && <Notice tone="indigo">Uses invented sample data, for demos only.</Notice>}
      {form.provider === 'canvas' && (
        <>
          <Field id={`${id}-url`} label="Base URL" error={errors.baseUrl}>
            <TextInput id={`${id}-url`} value={form.baseUrl} onChange={set('baseUrl')} placeholder="https://school.instructure.com" autoComplete="off" />
          </Field>
          <Field id={`${id}-token`} label="Access token" error={errors.token} hint={secretHint}>
            <TextInput id={`${id}-token`} type="password" value={form.token} onChange={set('token')} autoComplete="new-password" />
          </Field>
          <Field id={`${id}-account`} label="Account ID" hint="Optional. The root account is 1." error={errors.accountId}>
            <TextInput id={`${id}-account`} value={form.accountId} onChange={set('accountId')} placeholder="1" autoComplete="off" />
          </Field>
        </>
      )}
      {form.provider === 'oneroster' && (
        <>
          <Field id={`${id}-url`} label="Base URL" error={errors.baseUrl}>
            <TextInput id={`${id}-url`} value={form.baseUrl} onChange={set('baseUrl')} placeholder="https://sis.school.edu" autoComplete="off" />
          </Field>
          <Field id={`${id}-token-url`} label="Token URL" error={errors.tokenUrl}>
            <TextInput id={`${id}-token-url`} value={form.tokenUrl} onChange={set('tokenUrl')} placeholder="https://sis.school.edu/oauth/token" autoComplete="off" />
          </Field>
          <Field id={`${id}-client`} label="Client ID" error={errors.clientId}>
            <TextInput id={`${id}-client`} value={form.clientId} onChange={set('clientId')} autoComplete="off" />
          </Field>
          <Field id={`${id}-secret`} label="Client secret" error={errors.clientSecret} hint={secretHint}>
            <TextInput id={`${id}-secret`} type="password" value={form.clientSecret} onChange={set('clientSecret')} autoComplete="new-password" />
          </Field>
          <Field id={`${id}-final`} label="Final grade category" hint="Optional. Defaults to Final Grade." error={errors.finalCategory}>
            <TextInput id={`${id}-final`} value={form.finalCategory} onChange={set('finalCategory')} placeholder="Final Grade" autoComplete="off" />
          </Field>
        </>
      )}

      <Field id={`${id}-schedule`} label="Sync schedule">
        <Select id={`${id}-schedule`} value={form.schedule} onChange={set('schedule')}>
          {SCHEDULES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </Select>
      </Field>
      <p className="m-0 text-[13px] text-slate"><span className="font-semibold">Match students by:</span> Email</p>
      <p className="m-0 text-xs text-muted">Synced data is overwritten on the next sync.</p>

      {failure && <Notice tone="pink" role="status">{failure}</Notice>}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" disabled={busy}>{busy ? 'Testing…' : 'Test and connect'}</Button>
        {onCancel && <Button variant="secondary" onClick={onCancel}>Cancel</Button>}
      </div>
    </form>
  )
}
