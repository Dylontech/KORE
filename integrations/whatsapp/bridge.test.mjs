import assert from 'node:assert/strict'
import test from 'node:test'
import { convertChange, convertChat, convertContact, convertMessage, MAX_TEXT, textOf } from './convert.mjs'

const PN = '5215550001111@s.whatsapp.net'
const LID = '99887766@lid'

test('text, captions, media and wrappers', () => {
  assert.equal(textOf({ conversation: 'hola' }), 'hola')
  assert.equal(textOf({ extendedTextMessage: { text: 'x'.repeat(9000) } }).length, MAX_TEXT)
  assert.equal(textOf({ ephemeralMessage: { message: { conversation: 'temporal' } } }), 'temporal')
  assert.equal(textOf({ imageMessage: { caption: 'playa' } }), '[foto] playa')
  assert.equal(textOf({ audioMessage: {} }), '[audio]')
  assert.equal(textOf({ reactionMessage: { text: '👍' } }), null)
  assert.equal(textOf({ protocolMessage: {} }), null)
  assert.equal(textOf(null), null)
})

test('messages report both identities of a person', () => {
  const item = { key: { id: 'A', remoteJid: LID, remoteJidAlt: PN }, pushName: 'Ana', messageTimestamp: { toString: () => '1700000000' }, message: { conversation: 'hola' } }
  assert.deepEqual(convertMessage(item, true), {
    id: 'A', chat: LID, sender: LID, mine: false, name: 'Ana', time: 1700000000, text: 'hola', live: true, alias: { lid: LID, pn: PN }
  })
  const group = { key: { id: 'B', remoteJid: '123@g.us', participant: PN.replace('@', ':4@') }, message: { conversation: 'x' } }
  assert.equal(convertMessage(group, false).sender, PN)
  assert.equal(convertMessage({ key: { id: 'C', remoteJid: 'status@broadcast' }, message: { conversation: 'x' } }, true), null)
})

test('edits and deletions change the stored text; receipts do not', () => {
  const key = { id: 'A', remoteJid: PN }
  assert.equal(convertChange({ key, update: { message: null } }).text, '[mensaje eliminado]')
  assert.equal(convertChange({ key, update: { message: { editedMessage: { message: { conversation: 'nuevo' } } } } }).text, 'nuevo')
  assert.equal(convertChange({ key, update: { status: 3 } }), null)
})

test('unread is a total only in the history', () => {
  assert.equal(convertChat({ id: PN, unreadCount: 4 }, true).unread, 4)
  assert.equal(convertChat({ id: PN, unreadCount: 1 }), null)
  assert.equal(convertChat({ id: PN, unreadCount: null }).unread, 0)
  assert.equal(convertChat({ id: PN, muteEndTime: -1 }).muted, -1)
})

test('contacts keep the saved name apart from the public one', () => {
  assert.deepEqual(convertContact({ id: PN, lid: LID, name: 'Ana López', notify: 'ana✨' }),
    { id: PN, name: 'Ana López', notify: 'ana✨', alias: { lid: LID, pn: PN } })
  assert.equal(convertContact({ id: '123@g.us', name: 'Grupo' }), null)
})
