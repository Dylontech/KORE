// Kore's link to WhatsApp: one JSON object per line on stdin and stdout, no ports and no decisions.
// Usage: node bridge.mjs <credentials folder>
import { createInterface } from 'node:readline'
import process from 'node:process'
import { join } from 'node:path'
import makeWASocket, {
  Browsers, DisconnectReason, downloadContentFromMessage, isJidBroadcast, isJidNewsletter, jidNormalizedUser, S_WHATSAPP_NET, useSqliteAuthState
} from '@whiskeysockets/baileys'
import {
  aliasOf, collect, convertChange, convertChat, convertContact, convertGroupRead, convertMessage, convertRead, convertRemoved,
  encode, isChat, LIMITS, MAX_TEXT
} from './convert.mjs'

const BATCH = 100
const ACK_TIMEOUT = 20_000
const MEDIA_TIMEOUT = 30_000
const VIDEO_TIMEOUT = 110_000
const PART = 3_000_000 // Kore reads lines of a limited length.
const LOGOUT_TIMEOUT = 8_000 // Kore waits 15 s.
const STOP = { // Repeating any of these would not help and could harm the account.
  [DisconnectReason.loggedOut]: 'logged_out',
  [DisconnectReason.forbidden]: 'refused',
  [DisconnectReason.connectionReplaced]: 'replaced',
  [DisconnectReason.multideviceMismatch]: 'refused'
}

process.umask(0o077)
// Dependencies print session keys. Nothing but this protocol may leave the process.
for (const level of ['log', 'info', 'warn', 'error', 'debug', 'trace', 'dir']) console[level] = () => {}
const quiet = { level: 'silent', child: () => quiet }
for (const level of ['trace', 'debug', 'info', 'warn', 'error', 'fatal']) quiet[level] = () => {}

const emit = (event, data = {}) => process.stdout.write(encode({ event, ...data }))
function emitAll(event, items) {
  const found = items.filter(Boolean)
  for (let i = 0; i < found.length; i += BATCH) emit(event, { items: found.slice(i, i + BATCH) })
}
function finish(state) {
  if (state) emit('state', { state })
  // Wait for the pipe: exiting now could cut the last line.
  process.stdout.write('', () => process.exit(0))
}

const folder = process.argv[2]
// Not one file per key: WhatsApp keeps a key for every message.
const { state: auth, saveCreds } = await useSqliteAuthState({ dbPath: join(folder, 'auth.sqlite3'), driver: 'node:sqlite' })
const sent = new Map() // For devices that ask for a repetition.
let socket
let online = false
let failures = 0
let leaving = false
let removed = false // WhatsApp confirmed that this device is no longer linked.

function connect() {
  socket = makeWASocket({
    auth,
    logger: quiet,
    browser: Browsers.ubuntu('Kore'),
    markOnlineOnConnect: false, // The phone keeps its own notifications.
    syncFullHistory: false,
    generateHighQualityLinkPreview: false,
    shouldIgnoreJid: jid => !!(isJidBroadcast(jid) || isJidNewsletter(jid)),
    getMessage: async key => sent.get(key.id)
  })
  const { ev } = socket
  ev.on('creds.update', () => saveCreds().catch(() => finish('storage')))
  ev.on('connection.update', update => connection(update).catch(() => finish('failed')))
  ev.on('messaging-history.set', ({ chats, contacts, messages, lidPnMappings }) => {
    emitAll('aliases', (lidPnMappings ?? []).map(({ lid, pn }) => aliasOf(lid, pn)))
    emitAll('contacts', (contacts ?? []).map(convertContact))
    emitAll('chats', (chats ?? []).map(chat => convertChat(chat, true)))
    emitAll('messages', (messages ?? []).map(message => ({ ...convertMessage(message, false), history: true }))
      .filter(message => message.id))
  })
  ev.on('lid-mapping.update', ({ lid, pn }) => emitAll('aliases', [aliasOf(lid, pn)]))
  ev.on('contacts.upsert', items => emitAll('contacts', items.map(convertContact)))
  ev.on('contacts.update', items => emitAll('contacts', items.map(convertContact)))
  ev.on('chats.upsert', items => emitAll('chats', items.map(chat => convertChat(chat))))
  ev.on('chats.update', items => emitAll('chats', items.map(chat => convertChat(chat))))
  ev.on('chats.delete', ids => emitAll('deleted', ids.filter(isChat).map(id => ({ id: jidNormalizedUser(id) }))))
  ev.on('groups.upsert', groups)
  ev.on('groups.update', groups)
  ev.on('messages.upsert', ({ messages, type }) =>
    emitAll('messages', messages.map(message => convertMessage(message, type === 'notify'))))
  ev.on('messages.update', items => {
    emitAll('changes', items.map(convertChange))
    emitAll('reads', items.map(convertRead))
  })
  ev.on('message-receipt.update', items => {
    const own = [auth.creds.me?.id, auth.creds.me?.lid].filter(Boolean).map(jidNormalizedUser)
    emitAll('reads', items.map(item => convertGroupRead(item, own)))
  })
  ev.on('messages.delete', ({ keys }) => emitAll('removed', (keys ?? []).map(convertRemoved)))
}

function groups(items) {
  emitAll('chats', items.map(group => convertChat({ id: group.id, name: group.subject })))
}

async function connection({ connection: status, lastDisconnect, qr }) {
  if (qr) emit('qr', { qr })
  if (status === 'open') {
    online = true
    failures = 0
    emit('state', { state: 'open', id: jidNormalizedUser(socket.user.id), lid: jidNormalizedUser(socket.user.lid), name: socket.user.name ?? '' })
    groups(Object.values(await socket.groupFetchAllParticipating().catch(() => ({}))))
  }
  if (status !== 'close') return
  online = false
  const code = lastDisconnect?.error?.output?.statusCode
  if (code === DisconnectReason.loggedOut) removed = true
  if (leaving) return
  if (STOP[code]) return finish(STOP[code])
  if (code !== DisconnectReason.restartRequired) {
    if (!auth.creds.me) return finish('expired') // Nobody scanned the code.
    failures++
    emit('state', { state: 'waiting' })
  }
  const wait = code === DisconnectReason.restartRequired ? 0 : Math.min(300, 2 ** Math.min(failures, 9)) * 1000
  setTimeout(connect, wait * (1 + Math.random() / 4))
}

async function send({ request, chat, text, id }) {
  if (!isChat(chat) || typeof text !== 'string' || !text.trim() || text.length > MAX_TEXT || !/^3EB0[0-9A-F]{18}$/.test(id))
    return emit('result', { request, outcome: 'invalid' })
  if (!online) return emit('result', { request, outcome: 'offline' })
  const content = { extendedTextMessage: { text } }
  sent.set(id, content)
  if (sent.size > 100) sent.delete(sent.keys().next().value)
  let timer
  try {
    // sendMessage would return before the server accepts it. Recheck awaitServerAck when upgrading Baileys.
    await Promise.race([
      socket.relayMessage(chat, content, { messageId: id, awaitServerAck: true }),
      new Promise((_, reject) => { timer = setTimeout(() => reject(new Error('timeout')), ACK_TIMEOUT) })
    ])
    emit('result', { request, outcome: 'sent' })
  } catch (error) {
    // Only an explicit rejection proves that it was not delivered.
    emit('result', { request, outcome: error?.message === 'Server rejected the message' ? 'rejected' : 'unknown' })
  } finally {
    clearTimeout(timer)
  }
}

async function media({ request, media: file }) {
  if (!online) return emit('result', { request, outcome: 'offline' })
  const limit = LIMITS[file?.kind]
  if (!limit) return emit('result', { request, outcome: 'invalid' })
  let timer
  try {
    const download = async () => collect(await downloadContentFromMessage({
      url: file.url, directPath: file.directPath, mediaKey: Buffer.from(file.mediaKey, 'base64')
    }, file.kind), limit)
    const data = await Promise.race([
      download(),
      new Promise((_, reject) => {
        timer = setTimeout(() => reject(new Error('timeout')), file.kind === 'video' ? VIDEO_TIMEOUT : MEDIA_TIMEOUT)
      })
    ])
    for (let i = 0; i < data.length; i += PART) emit('part', { request, data: data.subarray(i, i + PART).toString('base64') })
    emit('result', { request, outcome: 'media', size: data.length })
  } catch (error) {
    emit('result', { request, outcome: error?.large ? 'large' : 'failed' })
  } finally {
    clearTimeout(timer)
  }
}

async function logout() {
  leaving = true
  if (!auth.creds.me) removed = true // Nobody scanned the code: there is no device to remove.
  else if (online) {
    // socket.logout() does not wait for the answer. WhatsApp may also answer by closing the session.
    const answered = await socket.query({
      tag: 'iq',
      attrs: { to: S_WHATSAPP_NET, type: 'set', id: socket.generateMessageTag(), xmlns: 'md' },
      content: [{ tag: 'remove-companion-device', attrs: { jid: auth.creds.me.id, reason: 'user_initiated' } }]
    }, LOGOUT_TIMEOUT).then(() => true, () => false)
    if (answered) removed = true
    else await new Promise(resolve => setTimeout(resolve, 500))
  }
  emit('state', { state: removed ? 'logged_out' : 'left' })
  finish()
}

process.on('unhandledRejection', () => {})
process.on('uncaughtException', () => finish('failed'))
const input = createInterface({ input: process.stdin })
input.on('line', line => {
  let command
  try { command = JSON.parse(line) } catch { return }
  if (command?.action === 'send') send(command)
  else if (command?.action === 'media') media(command)
  else if (command?.action === 'logout') logout()
})
input.on('close', () => { if (!leaving) process.exit(0) }) // Kore stopped.
connect()
