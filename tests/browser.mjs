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
    if (containsPrivateData(route.request().url())) {
      problems.add('private URL parameter')
      return route.abort()
    }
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
  stage = 'checking the initial HTML before client scripts run'
  const staticPage = await browser.newPage({ javaScriptEnabled: false, serviceWorkers: 'block' })
  try {
    await staticPage.route('**/*', route =>
      new URL(route.request().url()).origin === origin ? route.continue() : route.abort())
    await staticPage.goto(origin, { waitUntil: 'domcontentloaded' })
    const form = staticPage.locator('form').filter({ has: staticPage.locator('#password') })
    assert.equal(await form.getAttribute('method'), 'post')
    assert.equal(await form.getAttribute('action'), '/backend/local/login')
    for (const control of ['#email', '#password', 'button[type=submit]']) {
      assert.ok(await form.locator(control).isDisabled())
    }
  } finally {
    await staticPage.close()
  }
  stage = 'private administrator login'
  const login = await visit('')
  const policy = login.headers()['content-security-policy']
  assert.ok(policy && policy.includes("'strict-dynamic'") && !policy.includes("'unsafe-eval'"))
  const nonce = policy.match(/'nonce-([^']+)'/)?.[1]
  assert.ok(nonce)
  await page.locator('#email').fill(fixture.email)
  await page.locator('#password').fill(fixture.password)
  assert.equal(await page.locator('#code, a[href*="sign-up"]').count(), 0)
  await button('Sign in').click()
  await page.waitForURL(url => !url.pathname.startsWith('/auth/'))
  const session = (await context.cookies()).find(c => c.name === 'mx_session')
  assert.ok(session?.httpOnly && session.sameSite === 'Lax')
  privateValues.push(session.value)
  assert.ok(!containsPrivateData(await page.evaluate(() => document.cookie)))
  console.log('Administrator signed in and session cookie protected')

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
  await page.getByText(/Projects are optional/).waitFor()
  await page.getByText(/Test on this computer using a .localhost address/).first().waitFor()
  await button('New project').click()
  await page.getByPlaceholder('Acme API').fill('Browser project')
  const signer = page.getByText('How to create a local public key')
  await signer.click()
  await page.getByText(/deploy\/project_key.py init/).waitFor()
  await signer.click()
  const issuer = page.locator('input[id$="-issuer"]')
  assert.equal(await issuer.inputValue(), 'https://localhost')
  assert.equal(await issuer.isVisible(), false)
  await page.getByText('Issuer and clock settings').click()
  assert.equal(await issuer.isVisible(), true)
  await page.locator('input[id$="-jwks"]').fill(fixture.publicKey)
  await page.locator('input[id$="-audience"]').fill('browser')
  await button('Create project').click()
  await closed()
  await page.getByText('Browser project', { exact: true }).first().waitFor()
  await button('Copy base URL').waitFor()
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
  const offlineCredential = (await response.json()).credential_id
  assert.ok(offlineCredential)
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
  stage = 'seeding a saved Canvas workflow'
  const tokenResponse = await context.request.post(origin + '/backend/local/token', { headers: { Origin: origin } })
  assert.ok(tokenResponse.ok())
  stage = 'reading synthetic access'
  const { token } = await tokenResponse.json()
  privateValues.push(token)
  const headers = { Authorization: 'Bearer ' + token, Origin: origin }
  stage = 'reading the test workspace'
  const bootstrap = await context.request.get(origin + '/backend/auth/bootstrap', { headers })
  assert.ok(bootstrap.ok())
  headers['X-Organization-ID'] = (await bootstrap.json()).organizations[0].id
  stage = 'selecting the test credential'
  const modelConfig = {
    integration_name: 'local_model', provider_id: 'openai', model_id: 'offline-test',
    credential_id: offlineCredential,
  }
  stage = 'saving the graph'
  const workflow = await context.request.post(origin + '/backend/workflows', {
    headers, data: { workflow_schema: {
      metadata: { name: 'Canvas prompts', version: '1.0.0' }, state_schema: { fields: {} },
      nodes: [
        { id: 'chat', type: 'llm', x: 320, y: 100,
          llm_config: { llm: modelConfig, user_prompt: 'Imported prompt', system_prompt: 'Check the first prompt.' } },
        { id: 'review', type: 'agent', x: 320, y: 490,
          agent_config: { llm: modelConfig, prompt_template: 'Legacy prompt', system_prompt: 'Check the second prompt.', tools: [] } },
      ],
      edges: [{ source: '__start__', target: 'chat' }, { source: 'chat', target: 'review' }],
    } },
  })
  assert.ok(workflow.ok())
  const canvasId = (await workflow.json()).id
  const initial = await context.request.get(origin + '/backend/workflows/' + canvasId, { headers })
  assert.ok(initial.ok())
  const initialGraph = (await initial.json()).workflow_schema
  assert.equal(initialGraph.nodes[0].config?.llm_config?.user_prompt, 'Imported prompt')
  assert.equal(initialGraph.nodes[1].config?.agent_config?.prompt_template, 'Legacy prompt')
  stage = 'opening the saved workflow'
  await visit('canvas/' + canvasId)
  const chatNode = page.locator('.react-flow__node[data-id="chat"]')
  const agentNode = page.locator('.react-flow__node[data-id="review"]')
  await chatNode.waitFor()
  await agentNode.waitFor()
  const editNode = async (canvasNode, placeholder, kind, expected, next) => {
    stage = 'selecting the ' + kind + ' card'
    await canvasNode.click()
    stage = 'finding the ' + kind + ' prompt field'
    const input = page.getByPlaceholder(placeholder, { exact: true }).first()
    await input.waitFor()
    stage = 'viewing the ' + kind + ' prompt'
    assert.equal(await input.inputValue(), expected)
    if (next !== undefined) {
      stage = 'updating the ' + kind + ' prompt'
      await input.fill(next)
      await input.blur()
      await canvasNode.getByText(next, { exact: true }).first().waitFor()
    }
  }
  const editLLM = (expected, next) => editNode(chatNode, 'Process the following: {{message}}', 'LLM', expected, next)
  const editAgent = (expected, next) => editNode(agentNode, 'Research: {{query}}', 'Agent', expected, next)
  await editLLM('Imported prompt', 'Read the sample.')
  await editAgent('Legacy prompt', 'Review {{chat}}')
  // Wait for the realtime service to flush its batch to the persistent graph.
  stage = 'awaiting persistence of the two editor changes'
  let persisted = false
  for (let i = 0; i < 80; i++) {
    const saved = await context.request.get(origin + '/backend/workflows/' + canvasId, { headers })
    assert.ok(saved.ok())
    const graph = (await saved.json()).workflow_schema
    const first = graph.nodes.find(node => node.id === 'chat')?.config?.llm_config
    const second = graph.nodes.find(node => node.id === 'review')?.config?.agent_config
    if (first?.user_prompt === 'Read the sample.' && second?.user_prompt === 'Review {{chat}}' &&
        second.prompt_template === second.user_prompt) {
      persisted = true
      break
    }
    await page.waitForTimeout(250)
  }
  assert.ok(persisted)
  stage = 'reopening the updated workflow'
  await page.reload()
  await editLLM('Read the sample.')
  await editAgent('Review {{chat}}')
  console.log('Current and legacy Canvas prompts survived editing and reload')

  stage = 'deploying the edited workflow'
  const deployment = await context.request.post(origin + '/backend/workflows/' + canvasId + '/deploy', {
    headers, data: {},
  })
  assert.ok(deployment.ok())
  stage = 'running the saved Canvas prompts'
  const launched = await context.request.post(origin + '/backend/workflows/run', {
    headers, data: { workflow_id: canvasId, input: {}, config: {}, ephemeral: true },
  })
  assert.ok(launched.ok())
  const runId = (await launched.json()).run_id
  let completed = false
  for (let attempt = 0; attempt < 60; attempt++) {
    const rows = await context.request.get(origin + '/backend/workflow-runs', {
      headers, params: { workflow_id: canvasId },
    })
    assert.ok(rows.ok())
    const run = (await rows.json()).runs.find(row => row.run_id === runId)
    assert.notEqual(run?.status, 'failed')
    if (run?.status === 'succeeded') {
      completed = true
      break
    }
    await page.waitForTimeout(500)
  }
  assert.ok(completed)
  console.log('The deployed Canvas workflow completed using the edited prompts')

  stage = 'checking settings, logs and the guide'
  for (const path of ['settings', 'settings/users', 'settings/mcp', 'user/api-keys',
    'analytics', 'logs', 'notifications', 'guide']) {
    stage = 'opening ' + path
    const response = await visit(path)
    assert.ok(response.ok() && !new URL(page.url()).pathname.startsWith('/auth/'))
    await page.waitForLoadState('networkidle')
  }
  stage = 'administrator invitation and workspace assignment'
  await visit('settings/users')
  const usersDialog = page.getByRole('dialog').filter({ has: page.getByRole('button', { name: 'Invite user' }) })
  await usersDialog.getByRole('button', { name: 'Invite user' }).click()
  const colleague = 'teammate@example.org'
  await page.locator('#user-email').fill(colleague)
  await page.getByRole('group', { name: 'Workspace access' }).getByRole('checkbox').first().check()
  await button('Create invitation').click()
  const activation = await page.getByLabel('Invitation link').inputValue()
  assert.ok(activation.startsWith(origin + '/auth/activate#invite='))
  privateValues.push(new URL(activation).hash.slice(8))
  await button('Done').click()
  const guest = await browser.newContext({ serviceWorkers: 'block' })
  try {
    await guest.route('**/*', route => new URL(route.request().url()).origin === origin ? route.continue() : route.abort())
    const signup = await guest.newPage()
    await signup.goto(activation)
    await signup.locator('#email').fill(colleague)
    assert.equal(new URL(signup.url()).hash, '')
    await signup.locator('#password').fill(fixture.password)
    await signup.getByRole('button', { name: 'Accept invitation' }).click()
    await signup.waitForURL(url => !url.pathname.startsWith('/auth/'))
    await signup.goto(origin + '/settings/users')
    await signup.getByRole('dialog').first().waitFor()
    assert.equal(await signup.getByRole('button', { name: 'Invite user' }).count(), 0)
    const secondName = 'Editorial workspace'
    const second = await context.request.post(origin + '/backend/organizations', {
      headers, data: { name: secondName },
    })
    assert.ok(second.ok())
    const secondId = (await second.json()).organization.id
    await visit('settings/users')
    const row = page.getByRole('button', { name: new RegExp(colleague) })
    await row.click()
    const assignments = page.getByRole('group', { name: 'Workspace access' })
    await assignments.getByRole('checkbox', { checked: true }).uncheck()
    await assignments.getByRole('checkbox', { name: secondName }).check()
    await button('Save changes').click()
    await row.filter({ hasText: secondName }).waitFor()
    const session = await guest.request.post(origin + '/backend/local/token', { headers: { Origin: origin } })
    const guestHeaders = { Authorization: 'Bearer ' + (await session.json()).token }
    const updated = await guest.request.get(origin + '/backend/auth/bootstrap', { headers: guestHeaders })
    assert.deepEqual((await updated.json()).organizations.map(org => org.id), [secondId])
    await row.click()
    await page.getByRole('checkbox', { name: 'Account enabled' }).uncheck()
    await button('Save changes').click()
    await page.getByText('Disabled', { exact: true }).first().waitFor()
    const response = await guest.request.post(origin + '/backend/local/token', { headers: { Origin: origin } })
    assert.equal(response.status(), 401)
  } finally {
    await guest.close()
  }
  console.log('Admin-only Users, private activation, workspace reassignment and session revocation verified')
  stage = 'checking the original themes'
  for (const theme of ['light', 'dark', 'midnight']) {
    await page.evaluate(value => localStorage.setItem('theme', value), theme)
    await page.reload()
    await page.locator('html.' + theme).waitFor({ state: 'attached' })
    const preview = await page.request.get(origin + '/' + theme + '.svg', { maxRedirects: 0 })
    const expected = readFileSync(new URL('../web/public/' + theme + '.svg', import.meta.url))
    if (!preview.ok() || !expected.equals(await preview.body())) throw new Error('Unexpected theme preview')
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
