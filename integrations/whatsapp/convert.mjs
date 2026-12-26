// Pure translation from Baileys events to the few fields Kore stores.
import { isJidGroup, isLidUser, isPnUser, jidNormalizedUser, normalizeMessageContent, proto } from '@whiskeysockets/baileys'

export const MAX_TEXT = 6000

const MEDIA = {
  imageMessage: '[foto]', videoMessage: '[video]', ptvMessage: '[video]', audioMessage: '[audio]',
  documentMessage: '[documento]', stickerMessage: '[sticker]', stickerPackMessage: '[stickers]',
  contactMessage: '[contacto]', contactsArrayMessage: '[contactos]',
  locationMessage: '[ubicación]', liveLocationMessage: '[ubicación]',
  pollCreationMessage: '[encuesta]', pollCreationMessageV2: '[encuesta]', pollCreationMessageV3: '[encuesta]',
  eventMessage: '[evento]', groupInviteMessage: '[invitación a un grupo]'
}

/** One protocol line. A cut or malformed emoji would leave half a character that Kore could not store. */
export const encode = data =>
  JSON.stringify(data, (_, value) => typeof value === 'string' ? value.toWellFormed() : value) + '\n'

export function number(value) {
  const result = typeof value === 'object' && value !== null ? Number(value.toString()) : Number(value ?? 0)
  return Number.isFinite(result) ? result : 0
}

/** Readable text, or null for anything that is not a message for a person. */
export function textOf(message) {
  const content = normalizeMessageContent(message)
  if (!content) return null
  const text = content.conversation || content.extendedTextMessage?.text
  if (text) return text.slice(0, MAX_TEXT)
  for (const [kind, label] of Object.entries(MEDIA)) {
    const part = content[kind]
    if (!part) continue
    const detail = part.caption || part.fileName || (kind.startsWith('poll') || kind === 'eventMessage' ? part.name : '')
    return detail ? `${label} ${detail}`.slice(0, MAX_TEXT) : label
  }
  return null
}

export const isChat = jid => !!(isPnUser(jid) || isLidUser(jid) || isJidGroup(jid))

/** WhatsApp names a person by phone or by LID. Report both so that Kore keeps one chat. */
export function aliasOf(first, second) {
  const ids = [first, second].filter(Boolean).map(jidNormalizedUser)
  const lid = ids.find(isLidUser)
  const pn = ids.find(isPnUser)
  return lid && pn ? { lid, pn } : null
}

export const LIMITS = { image: 10_000_000, sticker: 10_000_000, audio: 5_000_000, video: 50_000_000 }
const MAX_THUMB = 40_000
const FILES = {
  imageMessage: 'image', stickerMessage: 'sticker', videoMessage: 'video', ptvMessage: 'video', audioMessage: 'audio'
}
const base64 = bytes => Buffer.from(bytes).toString('base64')

/** What is needed to download a file later. Those to be seen only once stay on the phone. */
export function mediaOf(message) {
  if (['viewOnceMessage', 'viewOnceMessageV2', 'viewOnceMessageV2Extension'].some(kind => message?.[kind])) return null
  const content = normalizeMessageContent(message)
  const found = Object.keys(FILES).find(kind => content?.[kind])
  if (!found) return null
  const part = content[found]
  const kind = FILES[found]
  if (!part.mediaKey?.length || !(part.directPath || part.url) || part.viewOnce) return null
  if (part.isLottie || part.mimetype === 'application/was' || number(part.fileLength) > LIMITS[kind]) return null
  const thumb = kind === 'video' ? part.jpegThumbnail : null
  return {
    kind, url: part.url || '', directPath: part.directPath || '', mediaKey: base64(part.mediaKey),
    seconds: number(part.seconds), ...(thumb?.length && thumb.length < MAX_THUMB ? { thumb: base64(thumb) } : {})
  }
}

/** The whole file or an error: its integrity is only known at the end. */
export async function collect(stream, limit) {
  const chunks = []
  let size = 0
  for await (const chunk of stream) {
    size += chunk.length
    if (size > limit) { // Leaving the loop also closes the download.
      const error = new Error('large')
      error.large = true
      throw error
    }
    chunks.push(chunk)
  }
  return Buffer.concat(chunks)
}

export function convertMessage(item, live) {
  const key = item?.key
  if (!key?.id || !isChat(key.remoteJid)) return null
  const text = textOf(item.message)
  if (text === null) return null
  const group = !!isJidGroup(key.remoteJid)
  const media = group ? null : mediaOf(item.message)
  const sender = group ? key.participant || item.participant : key.remoteJid
  return {
    id: key.id,
    chat: jidNormalizedUser(key.remoteJid),
    sender: sender ? jidNormalizedUser(sender) : '',
    mine: !!key.fromMe,
    name: key.fromMe ? '' : item.pushName || '',
    time: number(item.messageTimestamp),
    text,
    live,
    ...(media ? { media } : {}),
    alias: group ? aliasOf(sender, key.participantAlt) : aliasOf(key.remoteJid, key.remoteJidAlt)
  }
}

export function convertChange({ key, update }) {
  if (!key?.id || !isChat(key.remoteJid) || !('message' in (update ?? {}))) return null
  const edited = update.message?.editedMessage?.message
  const text = update.message === null ? '[mensaje eliminado]' : edited ? textOf(edited) : null
  return text === null ? null : { id: key.id, chat: jidNormalizedUser(key.remoteJid), text, removed: update.message === null }
}

/** The user read a chat on another device: a read receipt for a message that is not theirs. */
export function convertRead({ key, update }) {
  if (!key?.id || key.fromMe || !isChat(key.remoteJid) || !(update?.status >= proto.WebMessageInfo.Status.READ)) return null
  return { id: key.id, chat: jidNormalizedUser(key.remoteJid) }
}

/** In groups the receipt names its reader. `own` are the two identities of this account. */
export function convertGroupRead({ key, receipt }, own) {
  if (!key?.id || !isJidGroup(key.remoteJid) || !receipt?.readTimestamp || !own.includes(receipt.userJid)) return null
  return { id: key.id, chat: jidNormalizedUser(key.remoteJid) }
}

export function convertRemoved(key) {
  return key?.id && isChat(key.remoteJid) ? { id: key.id, chat: jidNormalizedUser(key.remoteJid) } : null
}

/** `name` is only what the user saved. What the other person chooses goes in `notify`. */
export function convertContact(item) {
  if (!item?.id || !(isPnUser(item.id) || isLidUser(item.id))) return null
  const saved = item.name && item.name !== item.username ? item.name : ''
  return {
    id: jidNormalizedUser(item.id),
    name: saved,
    notify: item.notify || item.verifiedName || item.username || '',
    alias: aliasOf(item.phoneNumber || item.id, item.lid || item.id)
  }
}

/** Milliseconds, 0 for none or -1 for ever. The history may use seconds, and the largest integer for ever. */
function muteEnd(value) {
  const end = number(value)
  if (end < 0 || end > 1e14) return -1
  return end < 1e11 ? end * 1000 : end
}

/** `unread` is a total only in the history. Later updates just tell that the chat was read. */
export function convertChat(item, history = false) {
  if (!isChat(item?.id)) return null
  const chat = { id: jidNormalizedUser(item.id) }
  if (item.name) chat.name = item.name
  // In the history an empty value means unknown: it must not undo a mute already received.
  if (history ? number(item.muteEndTime) : item.muteEndTime !== undefined) chat.muted = muteEnd(item.muteEndTime)
  if (history) {
    chat.unread = Math.max(0, number(item.unreadCount))
    chat.time = number(item.conversationTimestamp)
    chat.alias = aliasOf(item.id, item.pnJid || item.lidJid)
  } else if (item.unreadCount === 0 || item.unreadCount === null) {
    chat.unread = 0
  }
  return Object.keys(chat).length > 1 ? chat : null
}
