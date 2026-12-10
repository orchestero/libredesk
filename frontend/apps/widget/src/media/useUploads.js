// Upload queue for chat attachments (Orchestero patch): compress, check size, upload with progress, retry on a
// flaky network (3 tries, 1 s / 3 s / 9 s), cancel, and keep a failed file with a Retry button instead of losing it.
// A retry sends the whole file again: the desk's upload endpoint has no resumable protocol.
import { reactive } from 'vue'
import { prepareFile, kindOf } from './prepare.js'

const RETRY_DELAYS = [1000, 3000, 9000]
let seq = 0

const transient = (error) => {
  if (error?.code === 'ERR_CANCELED') return false
  const status = error?.response?.status
  return !status || status >= 500 || status === 429 || status === 408
}

/**
 * `upload(conversationUUID, file, onProgress, signal)` sends one file and resolves the desk's message;
 * `t(key, fallback, params)` translates; hooks `onStart(item)`, `onDone(item, message)`, `onFail(item)`.
 */
export function useUploads({ upload, t, onStart, onDone, onFail }) {
  const items = reactive([])

  const remove = (item) => {
    const i = items.indexOf(item)
    if (i >= 0) items.splice(i, 1)
  }

  async function send(item) {
    item.status = 'uploading'
    item.error = ''
    item.progress = 0
    item.controller = new AbortController()
    onStart?.(item)
    for (let attempt = 0; ; attempt++) {
      try {
        const message = await upload(
          item.conversationUUID,
          item.file,
          (p) => (item.progress = p),
          item.controller.signal
        )
        item.status = 'done'
        item.progress = 1
        onDone?.(item, message)
        remove(item)
        return
      } catch (error) {
        if (error?.code === 'ERR_CANCELED' || item.controller.signal.aborted) {
          onFail?.(item)
          remove(item)
          return
        }
        if (transient(error) && attempt < RETRY_DELAYS.length) {
          item.status = 'retrying'
          await new Promise((r) => setTimeout(r, RETRY_DELAYS[attempt]))
          if (item.controller.signal.aborted) {
            onFail?.(item)
            remove(item)
            return
          }
          item.status = 'uploading'
          item.progress = 0
          continue
        }
        item.status = 'failed'
        item.error =
          error?.response?.data?.message ||
          t('media.uploadFailed', 'Could not send this file. Check your connection and try again.')
        onFail?.(item)
        return
      }
    }
  }

  /** Adds files to the queue; returns the errors of files that were refused before upload. */
  async function add(conversationUUID, files) {
    const refused = []
    for (const original of Array.from(files)) {
      const item = reactive({
        id: `up-${++seq}`,
        name: original.name || 'file',
        kind: kindOf(original),
        size: original.size,
        status: 'preparing',
        progress: 0,
        error: '',
        file: null,
        conversationUUID,
        controller: null,
        pendingID: null
      })
      items.push(item)
      const ready = await prepareFile(original, t)
      if (ready.error) {
        remove(item)
        refused.push(ready.error)
        continue
      }
      item.file = ready.file
      item.size = ready.file.size
      void send(item)
    }
    return refused
  }

  const cancel = (item) => {
    if (item.controller) item.controller.abort()
    if (item.status === 'failed' || item.status === 'preparing') remove(item)
  }
  const retry = (item) => void send(item)

  return { items, add, cancel, retry }
}
