import test from 'node:test'
import assert from 'node:assert/strict'
import path from 'node:path'
import { createServer } from 'vite'
import { JSDOM } from 'jsdom'

test('guidance sources require a reviewed version and explicit approval; source text stays escaped', async () => {
  const dom = new JSDOM('<div id="host"></div>', { url: 'http://localhost/admin/ai-settings' })
  const keys = ['window', 'document', 'navigator', 'HTMLElement', 'IS_REACT_ACT_ENVIRONMENT']
  const originals = Object.fromEntries(keys.map(k => [k, Object.getOwnPropertyDescriptor(globalThis, k)]))
  for (const [k, v] of Object.entries({ window: dom.window, document: dom.window.document, navigator: dom.window.navigator, HTMLElement: dom.window.HTMLElement, IS_REACT_ACT_ENVIRONMENT: true })) Object.defineProperty(globalThis, k, { configurable: true, writable: true, value: v })
  const React = await import('react'); const { act } = React
  const { createRoot } = await import('react-dom/client')
  const previousFetch = globalThis.fetch
  const requests = []; let approval = null
  globalThis.fetch = async (url, options = {}) => {
    const route = new URL(url, 'http://localhost').pathname
    requests.push({ route, ...options })
    if (route.endsWith('/approval')) {
      approval = options.method === 'DELETE' ? null : { ...JSON.parse(options.body), effective_from: '2027-01-01' }
      return options.method === 'DELETE' ? new Response(null, { status: 204 }) : Response.json({ approval })
    }
    if (route.endsWith('/review')) return Response.json({ documentId: 1, title: 'Test guide', status: 'ready', sha256: 'a'.repeat(64), approval, chunks: [{ index: 0, text: '<script>not executable</script> Tutoring guidance.' }] })
    if (options.method === 'POST') return Response.json({ id: 1 }, { status: 201 })
    return Response.json({ documents: [{ id: 1, title: 'Test guide', status: 'ready' }] })
  }
  const vite = await createServer({ root: path.resolve('.'), server: { middlewareMode: true, hmr: false }, appType: 'custom', logLevel: 'silent' })
  let root
  const flush = async () => { for (let i = 0; i < 6; i++) await act(async () => new Promise(r => setTimeout(r, 5))) }
  const change = async (id, value) => { const node = document.getElementById(id); const proto = node.tagName === 'SELECT' ? window.HTMLSelectElement.prototype : node.tagName === 'TEXTAREA' ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype; await act(async () => { Object.getOwnPropertyDescriptor(proto, 'value').set.call(node, value); node.dispatchEvent(new window.Event(node.tagName === 'SELECT' ? 'change' : 'input', { bubbles: true })) }); await flush() }
  const button = text => [...document.querySelectorAll('button')].find(n => n.textContent === text)
  try {
    const Component = (await vite.ssrLoadModule('/src/components/ai/GuidanceSources.jsx')).default
    root = createRoot(document.getElementById('host'))
    await act(async () => root.render(React.createElement(Component))); await flush()
    await change('guidance-document', '1')
    assert.match(document.body.textContent, /Not approved for student answers/)
    assert.equal(document.querySelector('script'), null)
    assert.match(document.body.textContent, /<script>not executable/)
    assert.equal(button('Approve reviewed version').disabled, true)
    await change('guidance-version', 'v1'); await change('guidance-start', '2027-01-01')
    assert.equal(button('Approve reviewed version').disabled, true)
    await act(async () => document.querySelector('input[type="checkbox"]').click()); await flush()
    assert.equal(requests.filter(r => r.route.endsWith('/approval')).length, 0)
    await act(async () => button('Approve reviewed version').click()); await flush()
    const request = requests.find(r => r.route.endsWith('/approval'))
    assert.deepEqual(JSON.parse(request.body), { version: 'v1', sha256: 'a'.repeat(64), effectiveFrom: '2027-01-01', effectiveUntil: null })
    assert.match(document.body.textContent, /Approval recorded/)
    await act(async () => button('Revoke approval').click()); await flush()
    assert.match(document.body.textContent, /Not approved for student answers/)
    await change('guidance-title', 'Reviewed guide')
    await change('guidance-text', 'Authorized source text.')
    await act(async () => document.querySelector('form').dispatchEvent(new window.Event('submit', { bubbles: true, cancelable: true }))); await flush()
    const uploaded = requests.find(r => r.route.endsWith('/knowledge') && r.method === 'POST')
    assert.deepEqual(JSON.parse(decodeURIComponent(uploaded.headers['X-Knowledge-Meta'])), { title: 'Reviewed guide', category: 'advising', audience: 'students' })
    assert.equal(new TextDecoder().decode(uploaded.body), 'Authorized source text.')
    assert.equal(document.getElementById('guidance-document').value, '1')

  } finally {
    if (root) await act(async () => root.unmount())
    await vite.close(); globalThis.fetch = previousFetch; dom.window.close()
    for (const [key, descriptor] of Object.entries(originals)) { if (descriptor) Object.defineProperty(globalThis, key, descriptor); else delete globalThis[key] }
  }
})
