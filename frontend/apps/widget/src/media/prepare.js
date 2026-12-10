// Client-side media handling for chat uploads (Orchestero patch): shrink photos before upload, check sizes, and
// give each file a clear reason when it cannot be sent. Video and audio are sent as recorded or picked; the
// server transcodes them (the desk's media worker), because an in-browser re-encode is slow and battery-heavy.

export const LIMITS = {
  imageLongEdge: 2048,
  imageQuality: 0.8,
  imageMaxBytes: 25 * 1024 * 1024,
  videoMaxBytes: 100 * 1024 * 1024,
  audioMaxBytes: 25 * 1024 * 1024,
  fileMaxBytes: 25 * 1024 * 1024,
  voiceMaxSeconds: 300
}

const RECOMPRESS = /^image\/(jpeg|jpg|png|webp|heic|heif|avif|bmp)$/i
const HEIC = /\.(heic|heif)$/i

export const kindOf = (file) => {
  const type = file.type || ''
  if (type.startsWith('image/') || HEIC.test(file.name)) return 'image'
  if (type.startsWith('video/')) return 'video'
  if (type.startsWith('audio/')) return 'audio'
  return 'file'
}

export const formatBytes = (n) =>
  n >= 1024 * 1024 ? `${(n / 1024 / 1024).toFixed(n >= 10 * 1024 * 1024 ? 0 : 1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`

/** The size limit for a file, by kind. */
export const limitFor = (file) =>
  ({ image: LIMITS.imageMaxBytes, video: LIMITS.videoMaxBytes, audio: LIMITS.audioMaxBytes })[kindOf(file)] ??
  LIMITS.fileMaxBytes

let webpEncode = null
async function canEncodeWebp() {
  if (webpEncode !== null) return webpEncode
  try {
    const c = document.createElement('canvas')
    c.width = c.height = 1
    const blob = await new Promise((r) => c.toBlob(r, 'image/webp', 0.8))
    webpEncode = !!blob && blob.type === 'image/webp'
  } catch {
    webpEncode = false
  }
  return webpEncode
}

async function decode(file) {
  // `from-image` applies the EXIF orientation, so the photo stays upright once the metadata is gone.
  if (typeof createImageBitmap === 'function') {
    try {
      return await createImageBitmap(file, { imageOrientation: 'from-image' })
    } catch {
      /* fall back to <img> (older Safari, HEIC in Safari) */
    }
  }
  const url = URL.createObjectURL(file)
  try {
    const img = new Image()
    img.decoding = 'async'
    img.src = url
    await img.decode()
    return img
  } finally {
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
}

function hasAlpha(ctx, w, h) {
  // Sample a grid: enough to tell a transparent logo from a photo without reading every pixel.
  const step = Math.max(1, Math.floor(Math.min(w, h) / 32))
  const data = ctx.getImageData(0, 0, w, h).data
  for (let y = 0; y < h; y += step) {
    for (let x = 0; x < w; x += step) if (data[(y * w + x) * 4 + 3] < 250) return true
  }
  return false
}

/**
 * A smaller copy of a photo: long edge <= 2048 px, JPEG (or WebP when the image has transparency and the browser
 * can encode it) at quality 0.8, re-drawn so EXIF and GPS metadata are gone; HEIC becomes JPEG. Returns the original
 * when it cannot be decoded here (HEIC outside Safari) or when the copy is not smaller.
 */
export async function compressImage(file) {
  const type = (file.type || '').toLowerCase()
  if (!(RECOMPRESS.test(type) || HEIC.test(file.name))) return file // GIF (animation), SVG: as they are
  let source
  try {
    source = await decode(file)
  } catch {
    return file
  }
  const w0 = source.width || source.naturalWidth
  const h0 = source.height || source.naturalHeight
  if (!w0 || !h0) return file
  const scale = Math.min(1, LIMITS.imageLongEdge / Math.max(w0, h0))
  const w = Math.max(1, Math.round(w0 * scale))
  const h = Math.max(1, Math.round(h0 * scale))
  const canvas = document.createElement('canvas')
  canvas.width = w
  canvas.height = h
  const ctx = canvas.getContext('2d', { willReadFrequently: true })
  ctx.drawImage(source, 0, 0, w, h)
  source.close?.()
  const alpha = (type === 'image/png' || type === 'image/webp') && hasAlpha(ctx, w, h)
  let out = 'image/jpeg'
  if (alpha) {
    if (!(await canEncodeWebp())) return scale < 1 ? await asPng(canvas, file) : file
    out = 'image/webp'
  }
  const blob = await new Promise((r) => canvas.toBlob(r, out, LIMITS.imageQuality))
  if (!blob) return file
  const converted = HEIC.test(file.name) || /heic|heif/.test(type)
  if (blob.size >= file.size && !converted) return file
  const ext = out === 'image/webp' ? 'webp' : 'jpg'
  const name = (file.name || 'photo').replace(/\.[^.]+$/, '') + '.' + ext
  return new File([blob], name, { type: out, lastModified: Date.now() })
}

async function asPng(canvas, file) {
  const blob = await new Promise((r) => canvas.toBlob(r, 'image/png'))
  if (!blob || blob.size >= file.size) return file
  return new File([blob], (file.name || 'image').replace(/\.[^.]+$/, '') + '.png', { type: 'image/png' })
}

/**
 * Ready to upload: `{ file }` (compressed when it is a photo) or `{ error }` with the reason for the user.
 * `t(key, fallback, params)` translates.
 */
export async function prepareFile(file, t) {
  let out = file
  if (kindOf(file) === 'image') {
    try {
      out = await compressImage(file)
    } catch {
      out = file
    }
  }
  const limit = limitFor(out)
  if (out.size > limit) {
    const kind = kindOf(out)
    return {
      error: t(
        `media.tooLarge.${kind}`,
        `"${file.name}" is ${formatBytes(out.size)}. ${kind === 'video' ? 'Videos' : 'Files'} up to ${formatBytes(limit)} can be sent.`,
        { name: file.name, size: formatBytes(out.size), limit: formatBytes(limit) }
      )
    }
  }
  if (out.size === 0) return { error: t('media.empty', `"${file.name}" is empty.`, { name: file.name }) }
  return { file: out }
}
