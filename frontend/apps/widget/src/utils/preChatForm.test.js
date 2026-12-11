import { describe, expect, test } from 'vitest'
import { inlineEmailField, noteParts, resolvePreChatForm, validEmail } from './preChatForm.js'

const legacy = {
  enabled: true,
  title: 'Before we start',
  fields: [{ key: 'email' }]
}

describe('resolvePreChatForm', () => {
  test('keeps legacy settings when audience settings are absent', () => {
    expect(resolvePreChatForm(legacy, true)).toEqual(legacy)
    expect(resolvePreChatForm(legacy, false)).toEqual(legacy)
  })

  test('selects the visitor form', () => {
    const config = {
      ...legacy,
      visitors: { enabled: true, title: 'Choose a plan', fields: [{ key: 'plan' }] },
      users: { enabled: true, title: 'What is the issue?', fields: [{ key: 'issue' }] }
    }

    expect(resolvePreChatForm(config, true)).toMatchObject({
      enabled: true,
      title: 'Choose a plan',
      fields: [{ key: 'plan' }]
    })
  })

  test('selects the logged-in user form', () => {
    const config = {
      ...legacy,
      visitors: { enabled: true, title: 'Choose a plan', fields: [{ key: 'plan' }] },
      users: { enabled: true, title: 'What is the issue?', fields: [{ key: 'issue' }] }
    }

    expect(resolvePreChatForm(config, false)).toMatchObject({
      enabled: true,
      title: 'What is the issue?',
      fields: [{ key: 'issue' }]
    })
  })

  test('keeps explicit disabled and empty audience values', () => {
    const config = {
      ...legacy,
      users: { enabled: false, title: '', fields: [] }
    }

    expect(resolvePreChatForm(config, false)).toMatchObject({ enabled: false, title: '', fields: [] })
  })

  test('global setting cannot be overridden by an audience', () => {
    const config = {
      ...legacy,
      enabled: false,
      visitors: { enabled: true, title: 'Choose a plan', fields: [{ key: 'plan' }] }
    }

    expect(resolvePreChatForm(config, true).enabled).toBe(false)
  })
})

describe('inline email (Orchestero patch)', () => {
  const email = { key: 'email', type: 'email', enabled: true, required: true, is_default: true }
  const config = {
    enabled: true,
    visitors: { enabled: true, title: 'Note', fields: [email] },
    users: { enabled: false, fields: [] }
  }

  test('visitors get the inline email field, signed-in users none', () => {
    expect(inlineEmailField(config, true)).toEqual(email)
    expect(inlineEmailField(config, false)).toBeNull()
  })

  test('a form with more fields stays the full form', () => {
    const more = { ...config, visitors: { ...config.visitors, fields: [email, { key: 'name', enabled: true }] } }
    expect(inlineEmailField(more, true)).toBeNull()
    expect(inlineEmailField({ ...config, enabled: false }, true)).toBeNull()
  })

  test('note links only https URLs', () => {
    expect(noteParts('We email you. [Privacy](https://example.com/privacy)')).toEqual([
      { text: 'We email you. ' },
      { text: 'Privacy', href: 'https://example.com/privacy' }
    ])
    expect(noteParts('[x](javascript:alert(1))')).toEqual([{ text: '[x](javascript:alert(1))' }])
  })

  test('email check', () => {
    expect(validEmail('a@b.co')).toBe(true)
    expect(validEmail(' a@b.co ')).toBe(true)
    expect(validEmail('a@b')).toBe(false)
    expect(validEmail('not an email')).toBe(false)
    expect(validEmail('x'.repeat(250) + '@b.co')).toBe(false)
  })
})
