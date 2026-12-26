// Pure translation from Baileys events to the few fields Kore stores.
import { isJidGroup, isLidUser, isPnUser, jidNormalizedUser, normalizeMessageContent } from '@whiskeysockets/baileys'

export const MAX_TEXT = 6000

const MEDIA = {
  imageMessage: '[foto]', videoMessage: '[video]', ptvMessage: '[video]', audioMessage: '[audio]',
  documentMessage: '[documento]', stickerMessage: '[sticker]', stickerPackMessage: '[stickers]',
  contactMessage: '[contacto]', contactsArrayMessage: '[contactos]',
  locationMessage: '[ubicación]', liveLocationMessage: '[ubicación]',
  pollCreationMessage: '[encuesta]', pollCreationMessageV2: '[encuesta]', pollCreationMessageV3: '[encuesta]',
  eventMessage: '[evento]', groupInviteMessage: '[invitación a un grupo]'
}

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

export function convertMessage(item, live) {
  const key = item?.key
  if (!key?.id || !isChat(key.remoteJid)) return null
  const text = textOf(item.message)
  if (text === null) return null
  const group = !!isJidGroup(key.remoteJid)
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
    alias: group ? aliasOf(sender, key.participantAlt) : aliasOf(key.remoteJid, key.remoteJidAlt)
  }
}

export function convertChange({ key, update }) {
  if (!key?.id || !isChat(key.remoteJid) || !('message' in (update ?? {}))) return null
  const edited = update.message?.editedMessage?.message
  const text = update.message === null ? '[mensaje eliminado]' : edited ? textOf(edited) : null
  return text === null ? null : { id: key.id, chat: jidNormalizedUser(key.remoteJid), text }
}

export function convertContact(item) {
  if (!item?.id || !(isPnUser(item.id) || isLidUser(item.id))) return null
  return {
    id: jidNormalizedUser(item.id),
    name: item.name || item.verifiedName || '',
    notify: item.notify || '',
    alias: aliasOf(item.phoneNumber || item.id, item.lid || item.id)
  }
}

/** `unread` is a total only in the history. Later updates just tell that the chat was read. */
export function convertChat(item, history = false) {
  if (!isChat(item?.id)) return null
  const chat = { id: jidNormalizedUser(item.id) }
  if (item.name) chat.name = item.name
  if (item.muteEndTime !== undefined) chat.muted = number(item.muteEndTime)  // Milliseconds; -1 is forever.
  if (history) {
    chat.unread = Math.max(0, number(item.unreadCount))
    chat.time = number(item.conversationTimestamp)
    chat.alias = aliasOf(item.id, item.pnJid || item.lidJid)
  } else if (item.unreadCount === 0 || item.unreadCount === null) {
    chat.unread = 0
  }
  return Object.keys(chat).length > 1 ? chat : null
}
