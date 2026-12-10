<template>
  <ul v-if="items.length" class="flex flex-col gap-1 px-2 pt-2" data-testid="upload-queue" aria-live="polite">
    <li
      v-for="item in items"
      :key="item.id"
      class="flex flex-col gap-1 rounded-md border px-2 py-1.5 text-xs"
      :data-status="item.status"
    >
      <div class="flex items-center gap-2 min-w-0">
        <component :is="icon(item.kind)" class="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
        <span class="truncate flex-1">{{ item.name }}</span>
        <span class="text-muted-foreground tabular-nums shrink-0">{{ label(item) }}</span>
        <Button
          v-if="item.status === 'failed'"
          type="button"
          size="sm"
          variant="outline"
          class="h-6 px-2 text-xs"
          @click="$emit('retry', item)"
          data-testid="upload-retry"
        >
          {{ t('media.retry', 'Retry') }}
        </Button>
        <Button
          type="button"
          size="sm"
          variant="ghost"
          class="h-6 w-6 p-0"
          @click="$emit('cancel', item)"
          :aria-label="t('media.cancel', 'Cancel')"
          data-testid="upload-cancel"
        >
          <X class="h-3.5 w-3.5" aria-hidden="true" />
        </Button>
      </div>
      <div
        v-if="item.status === 'uploading' || item.status === 'retrying' || item.status === 'preparing'"
        class="h-1 w-full rounded bg-muted overflow-hidden"
        role="progressbar"
        :aria-valuenow="Math.round(item.progress * 100)"
        aria-valuemin="0"
        aria-valuemax="100"
      >
        <div class="h-full bg-primary transition-[width] duration-150" :style="{ width: `${Math.round(item.progress * 100)}%` }" />
      </div>
      <p v-if="item.error" class="text-destructive" role="alert">{{ item.error }}</p>
    </li>
  </ul>
</template>

<script setup>
import { Image, Film, Mic, File as FileIcon, X } from 'lucide-vue-next'
import { Button } from '@shared-ui/components/ui/button'
import { formatBytes } from '@widget/media/prepare.js'

// Progress, cancel and retry of chat attachments (Orchestero patch).
const props = defineProps({ items: { type: Array, required: true }, t: { type: Function, required: true } })
defineEmits(['cancel', 'retry'])
const t = props.t
const icon = (kind) => ({ image: Image, video: Film, audio: Mic })[kind] || FileIcon
const label = (item) =>
  item.status === 'preparing'
    ? t('media.preparing', 'Preparing…')
    : item.status === 'retrying'
      ? t('media.retrying', 'Connection lost, retrying…')
      : item.status === 'failed'
        ? formatBytes(item.size)
        : `${Math.round(item.progress * 100)}% · ${formatBytes(item.size)}`
</script>
