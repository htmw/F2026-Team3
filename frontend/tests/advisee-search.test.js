import test from 'node:test'
import assert from 'node:assert/strict'
import path from 'node:path'
import { createServer } from 'vite'
import { JSDOM } from 'jsdom'

test('advisee header search filters API rows and preserves the query in the URL', async () => {
  const dom = new JSDOM('<div id="host"></div>', { url: 'http://localhost/advisor/advisees' })
  const originals = Object.fromEntries(['window', 'document', 'navigator', 'HTMLElement', 'IS_REACT_ACT_ENVIRONMENT'].map(k => [k, Object.getOwnPropertyDescriptor(globalThis, k)]))
  for (const [key, value] of Object.entries({ window: dom.window, document: dom.window.document, navigator: dom.window.navigator,
    HTMLElement: dom.window.HTMLElement, IS_REACT_ACT_ENVIRONMENT: true })) Object.defineProperty(globalThis, key, { configurable: true, writable: true, value })
  const React = await import('react')
  const { act } = React
  const { createRoot } = await import('react-dom/client')
  const { MemoryRouter, useLocation } = await import('react-router-dom')
  const previousFetch = globalThis.fetch
  const queries = []
  const students = [
    { studentId: 101, name: 'Santos S.', fullName: 'Santos Shel', initials: 'SS', credits: 21, requiredCredits: 30, gpa: '3.23', status: 'On track' },
    { studentId: 102, name: 'Dara G.', fullName: 'Dara Grove', initials: 'DG', credits: 6, requiredCredits: 30, gpa: '2.65', status: 'Needs attention' },
  ]
  globalThis.fetch = async url => {
    const target = new URL(url, 'http://localhost')
    if (target.pathname.endsWith('/auth/me')) return Response.json({ user: { role: 'advisor', initials: 'SS' } })
    if (target.pathname.endsWith('/auth/config')) return Response.json({})
    if (target.pathname.endsWith('/users/me/badges')) return Response.json({ badges: {} })
    assert.ok(target.pathname.endsWith('/advisor/advisees'), target.pathname)
    const q = target.searchParams.get('q') ?? ''
    queries.push(q)
    return Response.json({ rows: students.filter(s => s.fullName.toLowerCase().includes(q.toLowerCase())), total: 2,
      subtitle: '2 students', tabs: [{ label: 'All', count: 2 }] })
  }
  const vite = await createServer({ root: path.resolve('.'), server: { middlewareMode: true, hmr: false }, appType: 'custom', logLevel: 'silent' })
  let root
  try {
    const { AuthProvider } = await vite.ssrLoadModule('/src/auth/AuthContext.jsx')
    const { ToastProvider } = await vite.ssrLoadModule('/src/components/ui/Toast.jsx')
    const Advisees = (await vite.ssrLoadModule('/src/pages/advisor/Advisees.jsx')).default
    const Location = () => React.createElement('output', { id: 'location' }, useLocation().search)
    root = createRoot(document.getElementById('host'))
    await act(async () => root.render(React.createElement(MemoryRouter, { initialEntries: ['/advisor/advisees'] },
      React.createElement(AuthProvider, null, React.createElement(ToastProvider, null, React.createElement(Advisees), React.createElement(Location))))))
    const flush = async () => { for (let i = 0; i < 8; i++) await act(async () => new Promise(r => setTimeout(r, 50))) }
    await flush()
    const previewLinks = () => [...document.querySelectorAll('a')]
    // Change selection through filtering after a different student's preview was mounted.
    const dara = [...document.querySelectorAll('button')].find(node => node.textContent.includes('Dara G.'))
    await act(async () => dara.click())
    await flush()
    assert.equal(previewLinks().find(node => node.textContent === 'Open full record').getAttribute('href'), '/advisor/advisees/102')
    const input = document.querySelector('input[type="search"]')
    assert.equal(input.placeholder, 'Search by name…')
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set
    await act(async () => { setter.call(input, 'Santos'); input.dispatchEvent(new window.Event('input', { bubbles: true })) })
    await flush()
    assert.equal(previewLinks().find(node => node.textContent === 'Open full record').getAttribute('href'), '/advisor/advisees/101')
    assert.equal(previewLinks().find(node => node.textContent === 'Book meeting').getAttribute('href'), '/advisor/meetings?book=101')
    assert.ok(queries.includes('Santos'))
    assert.equal(document.querySelector('#location').textContent, '?q=Santos')
    assert.match(document.querySelector('[aria-label="Advisee list"]').textContent, /Santos/)
    assert.doesNotMatch(document.querySelector('[aria-label="Advisee list"]').textContent, /Dara/)
    await act(async () => { setter.call(input, ''); input.dispatchEvent(new window.Event('input', { bubbles: true })) })
    await flush()
    assert.equal(document.querySelector('#location').textContent, '')
    assert.match(document.querySelector('[aria-label="Advisee list"]').textContent, /Dara/)
  } finally {
    if (root) await act(async () => root.unmount())
    await vite.close()
    globalThis.fetch = previousFetch
    dom.window.close()
    for (const [key, descriptor] of Object.entries(originals)) { if (descriptor) Object.defineProperty(globalThis, key, descriptor); else delete globalThis[key] }
  }
})
