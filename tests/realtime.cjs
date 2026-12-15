// Called by native_install.py with disposable session cookies on a private pipe.
const { io } = require('../web/node_modules/socket.io-client')
const { readFileSync } = require('node:fs')
const assert = require('node:assert/strict')
const { origin, session1, session2, organizationId, workflowId } = JSON.parse(readFileSync(0, 'utf8'))
const sockets = []

function connect(session, org = organizationId) {
  const socket = io(origin, {
    extraHeaders: { Origin: origin, Cookie: 'mx_session=' + session },
    auth: { organizationId: org },
    forceNew: true,
    reconnection: false,
    transports: ['websocket'],
    timeout: 5000
  })
  sockets.push(socket)
  return socket
}

function receive(socket, event, timeout = 8000) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error(event)), timeout)
    socket.once(event, data => {
      clearTimeout(timer)
      resolve(data)
    })
  })
}

async function join(session) {
  const socket = connect(session)
  await receive(socket, 'connect')
  const joined = receive(socket, 'joined')
  socket.emit('join-workflow', { workflowId })
  assert.equal((await joined).workflowId, workflowId)
  return socket
}

async function run() {
  assert.equal(new URL(origin).hostname, 'localhost')
  await receive(connect(session1, crypto.randomUUID()), 'connect_error')
  const first = await join(session1)
  const second = await join(session2)
  const changed = receive(first, 'cursor_moved')
  second.emit('cursor:move', { x: 47, y: 8, nodeId: 'answer' })
  const cursor = await changed
  assert.equal(cursor.x, 47)
  assert.equal(cursor.y, 8)
  assert.equal(cursor.workflowId, workflowId)
  // Revoke the workspace while both sockets are still connected.
  const admin = { Origin: origin, Cookie: 'mx_session=' + session1 }
  const token = await fetch(origin + '/backend/local/token', { method: 'POST', headers: admin })
  assert.ok(token.ok)
  const headers = { Origin: origin, Authorization: 'Bearer ' + (await token.json()).token }
  const users = await fetch(origin + '/backend/local/users', { headers })
  assert.ok(users.ok)
  const person = (await users.json()).users.find(u => !u.admin && u.workspaces.includes(organizationId))
  assert.ok(person)
  const removed = receive(second, 'disconnect', 12000)
  const update = await fetch(origin + '/backend/local/users/' + person.id, {
    method: 'PUT', headers: { ...headers, 'Content-Type': 'application/json' },
    body: JSON.stringify({ active: true, workspaces: person.workspaces.filter(id => id !== organizationId) })
  })
  assert.ok(update.ok)
  await removed
  await receive(connect(session2), 'connect_error')
  assert.ok(first.connected)

  const disconnected = receive(first, 'disconnect', 12000)
  const res = await fetch(origin + '/backend/local/logout', {
    method: 'POST', headers: admin
  })
  assert.equal(res.ok, true)
  await disconnected
  process.stdout.write('Two-person collaboration, workspace revocation and logout OK\n')
}

run().catch(() => {
  process.stderr.write('Realtime check failed\n')
  process.exitCode = 1
}).finally(() => sockets.forEach(socket => socket.disconnect()))
