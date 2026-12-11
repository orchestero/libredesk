export const resolvePreChatForm = (config = {}, isVisitor = true) => {
  const audience = isVisitor ? config.visitors : config.users
  if (!audience || typeof audience !== 'object') return config

  return {
    ...config,
    enabled: Boolean(config.enabled && (audience.enabled ?? true)),
    title: audience.title ?? config.title,
    fields: audience.fields ?? config.fields
  }
}

// Orchestero patch: a visitor form that asks only for the email address is shown inline above the composer (the
// chat, its greeting and the attach/voice buttons stay visible) instead of a separate form screen. Returns that
// email field, or null when the full form applies (several fields, an identified user, a started conversation).
export const inlineEmailField = (config = {}, isVisitor = true) => {
  const form = resolvePreChatForm(config || {}, isVisitor)
  if (!form?.enabled || form.handoff_only) return null
  const fields = (form.fields || []).filter((field) => field.enabled)
  if (fields.length !== 1 || fields[0].key !== 'email') return null
  return fields[0]
}

// Short note under the email field; `[text](https://...)` becomes a link (e.g. the product's privacy page).
export const noteParts = (text = '') => {
  const out = []
  const re = /\[([^\]]+)\]\((https:\/\/[^\s)]+)\)/g
  let last = 0
  let m
  while ((m = re.exec(text))) {
    if (m.index > last) out.push({ text: text.slice(last, m.index) })
    out.push({ text: m[1], href: m[2] })
    last = m.index + m[0].length
  }
  if (last < text.length) out.push({ text: text.slice(last) })
  return out
}

// Same rule as the server (stringutil.ValidEmail, 254 characters at most), checked before the first message.
export const validEmail = (value = '') => {
  const v = String(value).trim()
  return v.length > 3 && v.length <= 254 && /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v)
}
