import test from 'node:test'
import assert from 'node:assert/strict'
import path from 'node:path'
import { createServer } from 'vite'
import { JSDOM } from 'jsdom'

test('student and advisor support views preserve the shared workflow', async (t) => {
  const dom = new JSDOM('<!doctype html><div id="host"></div>', { url: 'http://localhost/student' })
  const originals = Object.fromEntries(['window', 'document', 'navigator', 'HTMLElement', 'IS_REACT_ACT_ENVIRONMENT'].map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)]))
  for (const [key, value] of Object.entries({ window: dom.window, document: dom.window.document,
    navigator: dom.window.navigator, HTMLElement: dom.window.HTMLElement, IS_REACT_ACT_ENVIRONMENT: true })) {
    Object.defineProperty(globalThis, key, { configurable: true, writable: true, value })
  }
  const React = await import('react')
  const { act } = React
  const { createRoot } = await import('react-dom/client')
  const { MemoryRouter } = await import('react-router-dom')
  const previousFetch = globalThis.fetch
  const rows = []
  let studentFailure = false
  let draftFailure = false
  let pendingSave = null
  let saveStarted = false
  const requests = []
  globalThis.fetch = async (url, options = {}) => {
    const route = new URL(url, 'http://localhost').pathname.replace(/^\/api(?:\/v1)?/, '')
    requests.push({ route, method: options.method ?? 'GET', body: options.body && JSON.parse(options.body) })
    if (route === '/students/me/interventions' && studentFailure) {
      return new Response(JSON.stringify({ error: { message: 'Synthetic read failure' } }), { status: 503 })
    }
    if (route.endsWith('/interventions/draft')) {
      if (draftFailure) return Response.json({ error: { message: 'Gemini drafting unavailable' } }, { status: 503 })
      return Response.json({ title: 'Review your course workload', description: 'Discuss next steps with your advisor.',
        rationale: 'Your current courses give the discussion a starting point.', sources: ['Degree requirements'], requiresReview: true, provider: 'Gemini' })
    }
    if (options.method === 'POST') {
      const body = JSON.parse(options.body)
      rows.push({ id: rows.length + 1, studentId: 101, advisorId: 1, status: 'open', ...body })
      return Response.json(rows.at(-1), { status: 201 })
    }
    if (options.method === 'PATCH') {
      saveStarted = true
      if (pendingSave) await pendingSave
      Object.assign(rows[0], JSON.parse(options.body))
      return Response.json(rows[0])
    }
    assert.ok(['/students/me/interventions', '/advisor/advisees/101/interventions'].includes(route), route)
    return Response.json({ interventions: rows.map(row => ({ ...row })) })
  }
  const vite = await createServer({ root: path.resolve('.'), server: { middlewareMode: true, hmr: false }, appType: 'custom', logLevel: 'silent' })
  let root
  const host = document.getElementById('host')
  const flush = async () => {
    for (let i = 0; i < 6; i++) await act(async () => new Promise(resolve => setTimeout(resolve, 5)))
  }
  const button = label => [...host.querySelectorAll('button')].find(node => node.textContent === label)
  try {
    const StudentSupport = (await vite.ssrLoadModule('/src/components/academics/StudentSupport.jsx')).default
    const { Interventions } = await vite.ssrLoadModule('/src/pages/advisor/StudentRecord.jsx')
    const render = async (Component, props) => {
      if (root) await act(async () => root.unmount())
      root = createRoot(host)
      await act(async () => root.render(React.createElement(MemoryRouter, null, React.createElement(Component, props))))
      await flush()
    }
    await t.test('empty student view remains useful and does not offer status editing', async () => {
      await render(StudentSupport)
      assert.match(host.textContent, /No support actions have been assigned/)
      assert.equal(host.querySelector('a').getAttribute('href'), '/student/messages')
      assert.ok(!button('Mark completed'))
    })
    await t.test('advisor creates a shared action with understandable field labels', async () => {
      await render(Interventions, { studentId: 101 })
      assert.match(host.textContent, /Shared with the student/)
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set
      const title = host.querySelector('#intervention-title')
      await act(async () => {
        setter.call(title, '  Discuss assignment workload  ')
        title.dispatchEvent(new window.Event('input', { bubbles: true }))
      })
      await act(async () => host.querySelector('form').dispatchEvent(new window.Event('submit', { bubbles: true, cancelable: true })))
      await flush()
      assert.equal(rows.length, 1)
      assert.equal(rows[0].title, 'Discuss assignment workload')
      assert.match(host.textContent, /Discuss assignment workload/)
      assert.ok(button('Mark in progress'))
    })
    await t.test('student reads shared support without private notes or action controls', async () => {
      rows[0].description = '<script>not executable</script>'
      await render(StudentSupport)
      assert.match(host.textContent, /Discuss assignment workload/)
      assert.match(host.textContent, /<script>not executable<\/script>/)
      assert.equal(host.querySelector('script'), null)
      assert.ok(!button('Mark in progress'))
      assert.ok(!host.textContent.includes('Private notes'))
    })
    await t.test('advisor progress saves disable duplicate actions and both roles show the same status', async () => {
      await render(Interventions, { studentId: 101 })
      let release
      pendingSave = new Promise(resolve => { release = resolve })
      await act(async () => button('Mark in progress').click())
      assert.equal(saveStarted, true)
      assert.equal(button('Saving…').disabled, true)
      assert.equal(button('Add support action').disabled, true)
      await act(async () => { release(); pendingSave = null })
      await flush()
      assert.equal(rows[0].status, 'in_progress')
      await render(StudentSupport)
      assert.match(host.textContent, /In progress/)
      await render(Interventions, { studentId: 101 })
      await act(async () => button('Mark completed').click())
      assert.equal(button('Save outcome and complete').disabled, true)
      await act(async () => {
        const field = host.querySelector('#support-outcome-1')
        Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set.call(field, 'Reviewed workload and agreed on next steps.')
        field.dispatchEvent(new window.Event('input', { bubbles: true }))
      })
      await act(async () => button('Save outcome and complete').click())
      await flush()
      assert.equal(rows[0].status, 'done')
      await render(StudentSupport)
      assert.match(host.textContent, /Completed/)
      assert.match(host.textContent, /Reviewed workload and agreed on next steps/)
    })
    await t.test('failed refresh hides stale support and provides an explicit retry', async () => {
      studentFailure = true
      await act(async () => button('Refresh').click())
      await flush()
      assert.match(host.textContent, /couldn’t load your support actions/)
      assert.ok(!host.textContent.includes('Discuss assignment workload'))
      assert.ok(!host.textContent.includes('No support actions have been assigned'))
      studentFailure = false
      await act(async () => button('Refresh').click())
      await flush()
      assert.match(host.textContent, /Discuss assignment workload/)
      assert.match(host.textContent, /Completed/)
    })
    await t.test('LLM source excerpts render as plain escaped text without invented links', async () => {
      const AiMessage = (await vite.ssrLoadModule('/src/components/ai/AiMessage.jsx')).default
      await render(AiMessage, { message: { kind: 'answer', text: 'Discuss this with your advisor.', sources: ['Reviewed guide'],
        citations: [{ id: 'doc-1-chunk-0', title: 'Reviewed guide', version: 'v1', quote: '<script>source text</script>' }] } })
      assert.match(host.textContent, /Source excerpts/)
      assert.match(host.textContent, /Reviewed guide \(v1\)/)
      assert.match(host.textContent, /<script>source text<\/script>/)
      assert.equal(host.querySelector('script'), null)
      assert.equal(host.querySelector('a'), null)
    })
    await t.test('Gemini drafting requires advisor review and explicit sharing; discard and failure never save', async () => {
      await render(Interventions, { studentId: 101 })
      const before = rows.length
      await act(async () => button('Draft support action').click())
      await flush()
      assert.equal(rows.length, before)
      assert.match(host.textContent, /Only you can see this draft/)
      assert.equal(host.querySelector('#intervention-title').value, 'Review your course workload')
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set
      await act(async () => {
        const field = host.querySelector('#intervention-title')
        setter.call(field, 'Advisor edited next step')
        field.dispatchEvent(new window.Event('input', { bubbles: true }))
      })
      await act(async () => button('Review and share').click())
      await flush()
      assert.equal(rows.length, before)
      assert.match(host.querySelector('[aria-label="Review support action"]').textContent, /Advisor edited next step/)
      await act(async () => button('Keep editing').click())
      assert.equal(button('Share support action'), undefined)
      await act(async () => button('Review and share').click())
      await act(async () => button('Share support action').click())
      await flush()
      assert.equal(rows.length, before + 1)
      assert.equal(requests.filter(r => r.method === 'POST' && !r.route.endsWith('/draft')).at(-1).body.title, 'Advisor edited next step')
      await act(async () => button('Draft support action').click())
      await flush()
      await act(async () => button('Discard draft').click())
      assert.equal(host.querySelector('#intervention-title').value, '')
      assert.equal(rows.length, before + 1)
      draftFailure = true
      await act(async () => button('Draft support action').click())
      await flush()
      assert.match(host.textContent, /Gemini drafting unavailable/)
      assert.equal(host.querySelector('#intervention-title').value, '')
      assert.equal(rows.length, before + 1)
      assert.equal(button('Add support action').disabled, true)
    })
    assert.equal(requests.filter(request => request.method === 'POST' && !request.route.endsWith('/draft')).length, 2)
    assert.equal(requests.filter(request => request.method === 'PATCH').length, 2)
    await t.test('concern links preserve selection and drafting sends identifiers rather than browser facts', async () => {
      const { ConcernActions } = await vite.ssrLoadModule('/src/components/academics/ConcernActions.jsx')
      const cutoff = '2027-02-08T23:59:59.999999Z'
      await render(ConcernActions, { studentId: 101, enrollmentId: 20014, cutoff,
        result: { status: 'scored_research_demo', evidence: { engagement_change: -0.4, overdue_assignments: 2 } } })
      const links = [...host.querySelectorAll('a')]
      assert.equal(links.length, 2)
      const target = new URL(links[0].getAttribute('href'), 'http://localhost')
      assert.equal(target.searchParams.get('concern'), 'engagement_decline')
      assert.equal(target.searchParams.get('enrollment'), '20014')
      assert.equal(target.searchParams.get('cutoff'), cutoff)
      assert.equal(target.searchParams.has('probability'), false)
      await render(ConcernActions, { studentId: 101, enrollmentId: 20014, cutoff,
        result: { status: 'unavailable', evidence: {} } })
      assert.match(host.textContent, /Review incomplete course data/)
      assert.equal(host.querySelectorAll('a').length, 1)
      const selection = { kind: 'engagement_decline', enrollmentId: 20014, cutoff }
      draftFailure = false
      const before = rows.length
      await render(Interventions, { studentId: 101, selectedConcern: selection })
      assert.match(host.textContent, /Selected concern: declining course activity/)
      await act(async () => button('Draft support action').click())
      await flush()
      const request = requests.filter(r => r.route.endsWith('/draft')).at(-1)
      assert.deepEqual(request.body, { concern: selection })
      assert.equal(rows.length, before)
      await act(async () => button('Discard draft').click())
    })
    await t.test('course summaries distinguish missing coverage from observed concerns without model jargon', async () => {
      const { CourseReviewSummary } = await vite.ssrLoadModule('/src/components/academics/CourseReviewSummary.jsx')
      await render(CourseReviewSummary, { result: { status: 'scored_research_demo', research_risk_probability: 0.91,
        evidence: { engagement_change: -0.4, overdue_assignments: 2 } } })
      assert.match(host.textContent, /activity is lower/)
      assert.match(host.textContent, /some work is overdue/)
      assert.match(host.textContent, /selected review date/)
      assert.doesNotMatch(host.textContent, /91%|SHAP|research|increases risk/)
      await render(CourseReviewSummary, { result: { status: 'unavailable', evidence: {} } })
      assert.match(host.textContent, /not enough observed course data/)
      assert.doesNotMatch(host.textContent, /lower|overdue|doing well/)
      await render(CourseReviewSummary, { result: { status: 'scored_research_demo', evidence: {} } })
      assert.match(host.textContent, /does not establish that the student is doing well/)
      await render(CourseReviewSummary, { result: { status: 'request_error' } })
      assert.ok(host.querySelector('[role="alert"]'))
    })
  } finally {
    if (root) await act(async () => root.unmount())
    await vite.close()
    globalThis.fetch = previousFetch
    dom.window.close()
    for (const [key, descriptor] of Object.entries(originals)) {
      if (descriptor) Object.defineProperty(globalThis, key, descriptor)
      else delete globalThis[key]
    }
  }
})
