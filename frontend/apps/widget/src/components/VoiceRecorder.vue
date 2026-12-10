<template>
  <div class="flex items-center gap-2 w-full" data-testid="voice-recorder">
    <template v-if="state === 'recording'">
      <span class="h-2 w-2 rounded-full bg-red-500 animate-pulse shrink-0" aria-hidden="true" />
      <canvas ref="wave" class="h-8 flex-1 min-w-0" width="240" height="32" aria-hidden="true" />
      <span class="text-xs tabular-nums text-muted-foreground shrink-0" data-testid="voice-time">{{ clock(elapsed) }} / {{ clock(maxSeconds) }}</span>
      <Button type="button" size="sm" variant="ghost" class="h-8 px-2" @click="discard" :aria-label="t('media.voice.discard', 'Discard recording')">
        <Trash2 class="h-4 w-4" aria-hidden="true" />
      </Button>
      <Button type="button" size="sm" class="h-8 px-3" @click="stop" data-testid="voice-stop">
        {{ t('media.voice.stop', 'Stop') }}
      </Button>
    </template>
    <template v-else-if="state === 'preview'">
      <audio :src="previewURL" controls class="h-8 flex-1 min-w-0" data-testid="voice-preview" />
      <span class="text-xs tabular-nums text-muted-foreground shrink-0">{{ clock(elapsed) }}</span>
      <Button type="button" size="sm" variant="ghost" class="h-8 px-2" @click="discard" :aria-label="t('media.voice.discard', 'Discard recording')">
        <Trash2 class="h-4 w-4" aria-hidden="true" />
      </Button>
      <Button type="button" size="sm" class="h-8 px-3" @click="send" data-testid="voice-send">
        {{ t('media.voice.send', 'Send') }}
      </Button>
    </template>
    <p v-if="error" class="text-xs text-destructive" role="alert">{{ error }}</p>
  </div>
</template>

<script setup>
import { ref, onMounted, onBeforeUnmount, nextTick } from 'vue'
import { Trash2 } from 'lucide-vue-next'
import { Button } from '@shared-ui/components/ui/button'
import { LIMITS } from '@widget/media/prepare.js'

// Voice message (Orchestero patch): records with the browser's MediaRecorder (Opus in WebM where supported, AAC in
// MP4 on Safari), shows a live waveform, stops by itself at 5 minutes, then lets the user listen before sending.
const props = defineProps({ t: { type: Function, required: true } })
const emit = defineEmits(['send', 'close'])
const t = props.t
const maxSeconds = LIMITS.voiceMaxSeconds

const state = ref('starting')
const error = ref('')
const elapsed = ref(0)
const wave = ref(null)
const previewURL = ref('')
let recorder = null
let stream = null
let chunks = []
let timer = null
let frame = 0
let audioCtx = null
let blob = null
let mime = ''

const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`

const pickMime = () =>
  ['audio/webm;codecs=opus', 'audio/mp4;codecs=mp4a.40.2', 'audio/mp4', 'audio/ogg;codecs=opus', 'audio/webm'].find(
    (m) => window.MediaRecorder?.isTypeSupported?.(m)
  ) || ''

function draw(analyser) {
  const canvas = wave.value
  if (!canvas) return
  const ctx = canvas.getContext('2d')
  const data = new Uint8Array(analyser.fftSize)
  const color = getComputedStyle(canvas).color || '#888'
  const loop = () => {
    analyser.getByteTimeDomainData(data)
    ctx.clearRect(0, 0, canvas.width, canvas.height)
    ctx.fillStyle = color
    const bars = 48
    const step = Math.floor(data.length / bars)
    for (let i = 0; i < bars; i++) {
      let peak = 0
      for (let j = 0; j < step; j++) peak = Math.max(peak, Math.abs(data[i * step + j] - 128))
      const h = Math.max(2, (peak / 128) * canvas.height)
      ctx.fillRect(i * (canvas.width / bars), (canvas.height - h) / 2, canvas.width / bars - 2, h)
    }
    frame = requestAnimationFrame(loop)
  }
  loop()
}

function cleanup() {
  clearInterval(timer)
  cancelAnimationFrame(frame)
  stream?.getTracks().forEach((tr) => tr.stop())
  stream = null
  audioCtx?.close?.()
  audioCtx = null
}

async function start() {
  if (!window.MediaRecorder || !navigator.mediaDevices?.getUserMedia) {
    error.value = t('media.voice.unsupported', 'Voice messages are not supported in this browser.')
    state.value = 'error'
    return
  }
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } })
  } catch (e) {
    error.value =
      e?.name === 'NotAllowedError'
        ? t('media.voice.denied', 'Microphone access was blocked. Allow it in the browser to record.')
        : t('media.voice.noMic', 'No microphone found.')
    state.value = 'error'
    return
  }
  mime = pickMime()
  recorder = new MediaRecorder(stream, mime ? { mimeType: mime, audioBitsPerSecond: 48000 } : undefined)
  chunks = []
  recorder.ondataavailable = (e) => e.data.size && chunks.push(e.data)
  recorder.onstop = () => {
    blob = new Blob(chunks, { type: recorder.mimeType || mime || 'audio/webm' })
    previewURL.value = URL.createObjectURL(blob)
    cleanup()
    state.value = 'preview'
  }
  recorder.start(1000)
  state.value = 'recording'
  const began = Date.now()
  timer = setInterval(() => {
    elapsed.value = (Date.now() - began) / 1000
    if (elapsed.value >= maxSeconds) stop()
  }, 200)
  await nextTick()
  try {
    audioCtx = new (window.AudioContext || window.webkitAudioContext)()
    const analyser = audioCtx.createAnalyser()
    analyser.fftSize = 1024
    audioCtx.createMediaStreamSource(stream).connect(analyser)
    draw(analyser)
  } catch {
    /* the waveform is a nicety; recording works without it */
  }
}

function stop() {
  if (recorder && recorder.state !== 'inactive') recorder.stop()
}

function discard() {
  if (recorder && recorder.state !== 'inactive') {
    recorder.onstop = null
    recorder.stop()
  }
  cleanup()
  if (previewURL.value) URL.revokeObjectURL(previewURL.value)
  emit('close')
}

function send() {
  if (!blob) return
  const type = blob.type.split(';')[0] || 'audio/webm'
  const ext = type.includes('mp4') ? 'm4a' : type.includes('ogg') ? 'ogg' : 'webm'
  const stamp = new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19)
  emit('send', new File([blob], `voice-${stamp}.${ext}`, { type }))
  if (previewURL.value) URL.revokeObjectURL(previewURL.value)
  emit('close')
}

onMounted(start)
onBeforeUnmount(() => {
  if (recorder && recorder.state !== 'inactive') {
    recorder.onstop = null
    recorder.stop()
  }
  cleanup()
})
</script>
