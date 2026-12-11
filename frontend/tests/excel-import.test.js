import test from 'node:test'
import assert from 'node:assert/strict'
import path from 'node:path'
import { createServer } from 'vite'
import { JSDOM } from 'jsdom'

test('import form sends Excel bytes and explicit sheet; CSV remains text and old Excel is rejected', async () => {
  const dom = new JSDOM('<div id="host"></div>', { url: 'http://localhost/admin/integrations' })
  const keys = ['window', 'document', 'navigator', 'HTMLElement', 'IS_REACT_ACT_ENVIRONMENT']
  const originals = Object.fromEntries(keys.map(k => [k, Object.getOwnPropertyDescriptor(globalThis, k)]))
  for (const [k, v] of Object.entries({ window: dom.window, document: dom.window.document, navigator: dom.window.navigator, HTMLElement: dom.window.HTMLElement, IS_REACT_ACT_ENVIRONMENT: true })) Object.defineProperty(globalThis, k, { configurable: true, writable: true, value: v })
  const React = await import('react'); const { act } = React
  const { createRoot } = await import('react-dom/client')
  const previousFetch = globalThis.fetch
  const requests = []; let done = 0
  globalThis.fetch = async (url, options) => { requests.push({ url, ...options }); return Response.json({ created: 1, updated: 0, skipped: [], message: 'Import complete', ...(String(url).includes('/imports/schedules') ? { assessments: [{ line: 2, assessmentId: 9001, offeringId: 101, version: 1, label: '<script>Coursework</script>' }] } : {}) }) }
  const vite = await createServer({ root: path.resolve(import.meta.dirname, '..'), server: { middlewareMode: true, hmr: false }, appType: 'custom' })
  let root
  const flush = async () => { await act(async () => { await new Promise(resolve => setTimeout(resolve, 10)) }) }
  const pick = async file => { const input = document.querySelector('input[type="file"]'); Object.defineProperty(input, 'files', { configurable: true, value: [file] }); await act(async () => input.dispatchEvent(new window.Event('change', { bubbles: true }))); await flush() }
  const submit = async () => { await act(async () => document.querySelector('form').dispatchEvent(new window.Event('submit', { bubbles: true, cancelable: true }))); await flush() }
  try {
    const Component = (await vite.ssrLoadModule('/src/components/admin/CsvImportForm.jsx')).default
    root = createRoot(document.getElementById('host'))
    await act(async () => root.render(React.createElement(Component, { onDone: () => done++ })))
    assert.match(document.querySelector('input[type="file"]').accept, /\.xlsx/)
    const bytes = new Uint8Array([80, 75, 3, 4]).buffer
    await pick({ name: 'grades.xlsx', size: 4, arrayBuffer: async () => bytes })
    const sheet = document.querySelector('input:not([type="file"])')
    await act(async () => { Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set.call(sheet, 'Course Grades'); sheet.dispatchEvent(new window.Event('input', { bubbles: true })) })
    await submit()
    const url = new URL(requests[0].url, 'http://localhost')
    assert.equal(url.searchParams.get('format'), 'xlsx')
    assert.equal(url.searchParams.get('sheet'), 'Course Grades')
    assert.equal(requests[0].body, bytes)
    assert.match(requests[0].headers['Content-Type'], /spreadsheetml/)
    await pick({ name: 'grades.csv', size: 12, text: async () => 'csv contents' })
    assert.equal(document.querySelector('input:not([type="file"])'), null)
    await submit()
    assert.equal(new URL(requests[1].url, 'http://localhost').searchParams.get('format'), 'csv')
    assert.equal(requests[1].body, 'csv contents')
    assert.equal(done, 2)
    const type = document.querySelector('select')
    await act(async () => { Object.getOwnPropertyDescriptor(window.HTMLSelectElement.prototype, 'value').set.call(type, 'submissions'); type.dispatchEvent(new window.Event('change', { bubbles: true })) })
    assert.match(document.body.textContent, /does not mark the feed complete/)
    await pick({ name: 'submissions.csv', size: 12, text: async () => 'submission contents' }); await submit()
    const submissionUrl = new URL(requests[2].url, 'http://localhost')
    assert.match(submissionUrl.pathname, /\/admin\/imports\/submissions$/)
    assert.equal(submissionUrl.searchParams.has('type'), false)
    assert.equal(requests[2].body, 'submission contents')
    assert.equal(done, 3)
    await act(async () => { Object.getOwnPropertyDescriptor(window.HTMLSelectElement.prototype, 'value').set.call(type, 'activity'); type.dispatchEvent(new window.Event('change', { bubbles: true })) })
    await pick({ name: 'activity.csv', size: 12, text: async () => 'activity contents' }); await submit()
    assert.match(new URL(requests[3].url, 'http://localhost').pathname, /\/admin\/imports\/activity$/)
    await act(async () => { Object.getOwnPropertyDescriptor(window.HTMLSelectElement.prototype, 'value').set.call(type, 'coverage'); type.dispatchEvent(new window.Event('change', { bubbles: true })) })
    await pick({ name: 'coverage.csv', size: 12, text: async () => 'coverage contents' })
    assert.equal(document.querySelector('button[type="submit"]').disabled, true)
    await submit(); assert.equal(requests.length, 4)
    await act(async () => document.querySelector('input[type="checkbox"]').click())
    await pick({ name: 'changed-coverage.csv', size: 12, text: async () => 'reviewed coverage contents' })
    assert.equal(document.querySelector('input[type="checkbox"]').checked, false)
    await act(async () => document.querySelector('input[type="checkbox"]').click()); await submit()
    const coverageUrl = new URL(requests[4].url, 'http://localhost')
    assert.match(coverageUrl.pathname, /\/admin\/imports\/coverage$/)
    assert.equal(coverageUrl.searchParams.get('confirmed'), 'true')
    assert.equal(done, 5)
    await pick({ name: 'grades.xls', size: 4 }); await act(async () => document.querySelector('input[type="checkbox"]').click()); await submit()
    assert.equal(requests.length, 5)
    assert.match(document.body.textContent, /Choose a .csv or .xlsx file/)
    await act(async () => { Object.getOwnPropertyDescriptor(window.HTMLSelectElement.prototype, 'value').set.call(type, 'schedules'); type.dispatchEvent(new window.Event('change', { bubbles: true })) })
    await pick({ name: 'schedules.csv', size: 12, text: async () => 'schedule contents' }); await submit()
    assert.match(new URL(requests[5].url, 'http://localhost').pathname, /\/admin\/imports\/schedules$/)
    assert.match(document.body.textContent, /assessment 9001, offering 101, version 1/)
    assert.match(document.body.textContent, /<script>Coursework/)
    assert.equal(document.querySelector('script'), null)
    assert.equal(done, 6)

  } finally {
    if (root) await act(async () => root.unmount())
    await vite.close(); globalThis.fetch = previousFetch; dom.window.close()
    for (const [key, descriptor] of Object.entries(originals)) { if (descriptor) Object.defineProperty(globalThis, key, descriptor); else delete globalThis[key] }
  }
})
