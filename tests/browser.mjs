// Browser tests receive only synthetic credentials through a pipe. Never capture page data.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { chromium } from 'playwright-core'

const fixture = JSON.parse(readFileSync(0, 'utf8'))
const { origin, providerKey } = fixture
assert.match(origin, /^http:\/\/localhost:\d{4,5}$/)
let stage = 'opening Chromium'
const problems = new Set()
const privateValues = [fixture.setup, fixture.password, fixture.providerKey]
const containsPrivateData = text => privateValues.some(value => text.includes(value))
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_EXECUTABLE_PATH, headless: true })
try {
  const context = await browser.newContext({
    viewport: { width: 1440, height: 900 }, colorScheme: 'dark', serviceWorkers: 'block',
  })
  await context.route('**/*', route => {
    if (containsPrivateData(route.request().url())) problems.add('private URL parameter')
    const url = new URL(route.request().url())
    if (url.origin === origin || ['data:', 'blob:', 'about:'].includes(url.protocol)) return route.continue()
    problems.add('external request')
    return route.abort()
  })
  await context.addInitScript(() => {
    document.addEventListener('securitypolicyviolation', event => {
      console.warn('blocked policy', event.effectiveDirective)
    })
  })
  const page = await context.newPage()
  page.on('console', message => {
    if (containsPrivateData(message.text())) problems.add('private console output')
    if (/^blocked policy [a-z-]+$/.test(message.text())) problems.add(message.text())
  })
  page.setDefaultTimeout(15_000)
  page.on('pageerror', () => problems.add('page error'))
  page.on('response', response => {
    if (response.status() >= 400) {
      const path = new URL(response.url()).pathname
      const route = ['documents/upload', 'documents/presign', 'documents/register', 'local/token', 'auth/bootstrap', 'files/upload'].find(suffix => path.endsWith('/' + suffix)) || path.split('/').map(segment => /^[a-z-]{1,26}$/.test(segment) ? segment : '*').join('/')
      problems.add([response.request().method(), route, response.status()].join(' '))
    }
  })
  page.on('websocket', socket => {
    if (new URL(socket.url()).origin !== origin.replace('http:', 'ws:')) problems.add('external socket')
  })
  const button = name => page.getByRole('button', { name, exact: true }).first()
  const visit = path => page.goto(origin + '/' + path, { waitUntil: 'domcontentloaded' })
  const upload = (name, body) => page.locator('input[type="file"]').first().setInputFiles({
    name, mimeType: 'text/plain', buffer: Buffer.from(body),
  })
  const closed = () => page.locator('[role="dialog"]').waitFor({ state: 'hidden' })
  stage = 'owner setup'
  const login = await visit('')
  const policy = login.headers()['content-security-policy']
  assert.ok(policy && policy.includes("'strict-dynamic'") && !policy.includes("'unsafe-eval'"))
  const nonce = policy.match(/'nonce-([^']+)'/)?.[1]
  assert.ok(nonce)
  await page.locator('#email').fill(fixture.email)
  await page.locator('#password').fill(fixture.password)
  await page.locator('#code').fill(fixture.setup)
  await button('Create owner account').click()
  await page.waitForURL(url => !url.pathname.startsWith('/auth/'))
  const session = (await context.cookies()).find(c => c.name === 'mx_session')
  assert.ok(session?.httpOnly && session.sameSite === 'Lax')
  privateValues.push(session.value)
  assert.ok(!containsPrivateData(await page.evaluate(() => document.cookie)))
  console.log('Owner registered and session cookie protected')

  stage = 'file upload'
  const files = await visit('files')
  const filesPolicy = files.headers()['content-security-policy']
  assert.ok(filesPolicy && !filesPolicy.includes(nonce))
  const file = 'example.txt'
  const registered = page.waitForResponse(r => new URL(r.url()).pathname === '/api/files/register')
  await upload(file, 'Local browser test')
  assert.ok((await registered).ok())
  await page.reload()
  await page.getByText(file, { exact: true }).first().waitFor()
  stage = 'opening the local editor'
  await page.getByText(file, { exact: true }).first().click()
  await page.locator('.monaco-editor .view-lines').first().waitFor()
  const saved = page.waitForResponse(r => r.request().method() === 'PUT' &&
    new URL(r.url()).pathname.endsWith('/content')).catch(() => null)
  await page.locator('.monaco-editor .view-lines').first().click()
  await page.keyboard.press('ControlOrMeta+A')
  await page.keyboard.type('Updated file')
  await page.keyboard.press('ControlOrMeta+S')
  assert.ok((await saved)?.ok())
  await page.reload()
  if (!(await page.locator('.monaco-editor').count())) {
    await page.getByText(file, { exact: true }).first().click()
  }
  await page.locator('.monaco-editor .view-lines').getByText(/Updated\s+file/).first().waitFor()
  console.log('Same-origin upload, edit, save and persistent file listing OK')

  stage = 'knowledge base creation'
  await visit('knowledge')
  await button('New knowledge base').click()
  await page.getByPlaceholder('My Knowledge Base').fill('Orchards')
  await button('Create').click()
  await closed()
  await page.getByRole('button', { name: /Orchards/ }).first().click()
  stage = 'document indexing'
  const statement = 'Apples are a fruit that grows in orchards.'
  const uploaded = page.waitForResponse(r => new URL(r.url()).pathname.endsWith('/documents/upload'))
  await upload('apples.txt', statement)
  assert.ok((await uploaded).ok())
  await page.getByText('apples.txt', { exact: true }).first().waitFor()
  await page.getByText(/1 chunks?/).first().waitFor({ timeout: 60_000 })
  stage = 'multilingual search'
  await page.getByRole('tab', { name: 'Search test' }).click()
  const query = page.getByLabel('Search query', { exact: true })
  await query.fill('elma meyvesi')
  await query.press('Enter')
  await page.getByText(statement).first().waitFor()
  console.log('Document upload, indexing and multilingual search OK')

  stage = 'project creation'
  await visit('projects')
  await button('New project').click()
  await page.getByPlaceholder('Acme API').fill('Browser project')
  await page.locator('input[id$="-jwks"]').fill(fixture.publicKey)
  await page.locator('input[id$="-audience"]').fill('browser')
  await button('Create project').click()
  await closed()
  await page.getByText('Browser project', { exact: true }).first().waitFor()
  console.log('Project configured with a locally generated public key')

  stage = 'selecting a local model'
  await visit('integrations')
  await page.waitForLoadState('networkidle')
  stage = 'opening the credential dialog'
  await button('Add credential').click()
  stage = 'locating the credential search box'
  await page.locator('[name="credentialToolSearch"]').fill('Local model')
  stage = 'matching a local model'
  await page.getByRole('dialog').getByRole('button', { name: /Local model/i }).first().click()
  stage = 'entering a local credential'
  await page.locator('[role=dialog] input[type="password"]').fill(providerKey)
  stage = 'choosing a credential name'
  await page.getByPlaceholder('Local model', { exact: true }).fill('Browser model')
  stage = 'testing and saving the credential'
  const checked = page.waitForResponse(r =>
    new URL(r.url()).pathname === '/api/credentials/test-temporary').catch(() => null)
  const created = page.waitForResponse(r =>
    new URL(r.url()).pathname === '/api/credentials' && r.request().method() === 'POST').catch(() => null)
  stage = 'submitting a local credential'
  await button('Create').click()
  stage = 'checking the local credential'
  const validated = await checked
  assert.ok(validated && validated.ok() && (await validated.json()).is_valid)
  stage = 'creating the local credential'
  const response = await created
  assert.ok(response && response.ok() && !(await response.text()).includes(providerKey))
  await closed()
  stage = 'viewing the credential list'
  await visit('integrations?view=credentials')
  await page.getByRole('button', { name: /View credentials for Local model/i }).click()
  await page.getByText('Browser model', { exact: true }).first().waitFor()
  assert.ok(await page.evaluate(values => ![localStorage, sessionStorage].some(
    storage => values.some(value => JSON.stringify(storage).includes(value))), privateValues))
  console.log('Local model validation, masked credential and browser storage OK')

  stage = 'opening Assistant'
  const models = page.waitForResponse(r => new URL(r.url()).pathname === '/api/models')
  await visit('')
  stage = 'loading the workspace model catalog'
  const catalog = await (await models).json()
  assert.ok(catalog.active?.some(row => row.integration_name === 'local_model' && row.id === 'offline-test'))
  const prompt = page.locator('textarea:visible').first()
  await prompt.waitFor()
  stage = 'selecting the configured local model'
  const choose = button('Model')
  const model = page.getByText('offline-test', { exact: true }).first()
  await choose.or(model).first().waitFor()
  if (await choose.isVisible()) {
    await choose.click()
    await model.click()
  }
  stage = 'sending an Assistant message'
  await prompt.fill('Please reply briefly.')
  await prompt.press('Enter')
  await page.getByText('Local response OK', { exact: true }).first().waitFor({ timeout: 30_000 })
  console.log('Assistant returned the fixture response through the local model')

  stage = 'workflow canvas'
  await visit('canvas')
  stage = 'rendering the starter workflow'
  await page.waitForURL(/\/canvas\/[a-z0-9-]{36}/)
  await page.locator('.react-flow').first().waitFor()
  const starter = page.url()
  stage = 'creating another workflow'
  await button('New workflow').click()
  await page.waitForURL(url => /\/canvas\/[a-z0-9-]{36}/.test(url.pathname) && url.href !== starter)
  await page.locator('.react-flow').first().waitFor()
  stage = 'checking settings, logs and the guide'
  for (const path of ['settings', 'settings/users', 'settings/mcp', 'user/api-keys',
    'analytics', 'logs', 'notifications', 'guide']) {
    stage = 'opening ' + path
    const response = await visit(path)
    assert.ok(response.ok() && !new URL(page.url()).pathname.startsWith('/auth/'))
    await page.waitForLoadState('networkidle')
  }
  stage = 'checking the original themes'
  for (const theme of ['light', 'dark', 'midnight']) {
    await page.evaluate(value => localStorage.setItem('theme', value), theme)
    await page.reload()
    await page.locator('html.' + theme).waitFor({ state: 'attached' })
  }
  console.log('Settings, API keys, MCP, usage, notifications, guide and three themes OK')
  assert.equal(problems.size, 0)
  console.log('Canvas, same-origin network and page health OK')
} catch (error) {
  // Browser errors can include input values, complete HTML or auth headers.
  console.error('Browser check stopped at', stage, error.name, [...problems])
  process.exitCode = 1
} finally {
  await browser.close()
}
