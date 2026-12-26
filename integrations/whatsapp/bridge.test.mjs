import assert from 'node:assert/strict'
import test from 'node:test'
import {
  collect, convertChange, convertChat, convertContact, convertGroupRead, convertMessage, convertRead, convertRemoved, encode,
  LIMITS, MAX_TEXT, mediaOf, textOf
} from './convert.mjs'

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

test('names chosen by the other side are never the saved one', () => {
  const business = convertContact({ id: PN, notify: undefined, verifiedName: 'Ana López' })
  assert.deepEqual([business.name, business.notify], ['', 'Ana López'])
  const user = convertContact({ id: PN, name: 'ana', username: 'ana' })
  assert.deepEqual([user.name, user.notify], ['', 'ana'])
})

test('a cut emoji still leaves valid text', () => {
  const line = encode({ text: textOf({ conversation: 'x'.repeat(MAX_TEXT - 1) + '😀' }) })
  assert.ok(JSON.parse(line).text.isWellFormed() && line.endsWith('\n') && !line.includes('\\ud83d'))
})

test('only what the user read counts as read', () => {
  const key = { id: 'A', remoteJid: PN, fromMe: false }
  assert.deepEqual(convertRead({ key, update: { status: 4 } }), { id: 'A', chat: PN })
  assert.equal(convertRead({ key, update: { status: 3 } }), null)
  assert.equal(convertRead({ key: { ...key, fromMe: true }, update: { status: 4 } }), null)
  const group = { key: { id: 'B', remoteJid: '123@g.us', fromMe: true }, receipt: { userJid: PN, readTimestamp: 5 } }
  assert.deepEqual(convertGroupRead(group, [PN, LID]), { id: 'B', chat: '123@g.us' })
  assert.equal(convertGroupRead(group, [LID]), null)
  assert.equal(convertGroupRead({ ...group, receipt: { userJid: PN, receiptTimestamp: 5 } }, [PN]), null)
  assert.deepEqual(convertRemoved(key), { id: 'A', chat: PN })
})

test('mutes use one unit and the history does not undo them', () => {
  assert.equal(convertChat({ id: PN, muteEndTime: null }).muted, 0)
  for (const empty of [null, undefined, 0]) assert.equal('muted' in convertChat({ id: PN, muteEndTime: empty }, true), false)
  assert.equal(convertChat({ id: PN, muteEndTime: 1800000000 }, true).muted, 1800000000000)
  assert.equal(convertChat({ id: PN, muteEndTime: 1800000000000 }).muted, 1800000000000)
  assert.equal(convertChat({ id: PN, muteEndTime: { toString: () => '18446744073709551615' } }, true).muted, -1)
})

test('files of a person can be downloaded later, except those to be seen once', () => {
  const file = { mediaKey: new Uint8Array([1, 2]), directPath: '/v/x', url: 'https://mmg.whatsapp.net/v/x' }
  const of = (message, remoteJid = PN) => convertMessage({ key: { id: 'A', remoteJid }, message }, true).media
  assert.deepEqual(of({ audioMessage: { ...file, seconds: 20 } }),
    { kind: 'audio', url: file.url, directPath: '/v/x', mediaKey: 'AQI=', seconds: 20 })
  assert.equal(of({ imageMessage: { ...file, jpegThumbnail: new Uint8Array(9) } }).thumb, undefined)
  assert.equal(of({ videoMessage: { ...file, jpegThumbnail: new Uint8Array([255]) } }).thumb, '/w==')
  assert.equal(of({ ephemeralMessage: { message: { stickerMessage: file } } }).kind, 'sticker')
  assert.equal(of({ audioMessage: file }, '123@g.us'), undefined)
  for (const message of [
    { viewOnceMessageV2: { message: { imageMessage: file } } }, { imageMessage: { ...file, viewOnce: true } },
    { stickerMessage: { ...file, isLottie: true } }, { imageMessage: { ...file, fileLength: LIMITS.image + 1 } },
    { imageMessage: { ...file, mediaKey: null } }, { documentMessage: file }, { conversation: 'hola' }, null
  ]) assert.equal(mediaOf(message), null)
})

test('a download is complete or fails', async () => {
  async function * stream(broken) {
    yield Buffer.from('abc')
    if (broken) throw new Error('mac')
    yield Buffer.from('def')
  }
  assert.equal((await collect(stream(), 6)).toString(), 'abcdef')
  await assert.rejects(collect(stream(), 5), error => error.large === true)
  await assert.rejects(collect(stream(true), 6), /mac/)
})
