<template>
  <div class="focus:ring-0 focus:outline-none">
    <ReplyButtons
      v-if="quickReplies.length"
      :replies="quickReplies"
      :disabled="isSending"
      align="end"
      class="px-2 pb-2"
      @select="sendQuickReply"
    />
    <!-- Attachments in flight: progress, cancel, retry (Orchestero patch) -->
    <UploadQueue :items="uploads.items" :t="tr" @cancel="uploads.cancel" @retry="uploads.retry" />
    <p v-if="refused.length" class="px-3 pt-2 text-xs text-destructive" role="alert" data-testid="upload-refused">
      {{ refused.join(' ') }}
    </p>
    <!-- Email before the first message (Orchestero patch): visitors without an identity give it once, so a reply
         reaches them by email when they have left the site -->
    <div v-if="askEmail" class="px-3 pt-2 border-t space-y-1" data-testid="prechat-email">
      <label :for="emailInputId" class="text-xs font-medium text-foreground">
        {{ emailField.label || $t('globals.terms.email') }}
      </label>
      <input
        :id="emailInputId"
        v-model="visitorEmail"
        type="email"
        inputmode="email"
        autocomplete="email"
        maxlength="254"
        :placeholder="emailField.placeholder || ''"
        :aria-invalid="emailTouched && !emailOk"
        :disabled="isSending"
        class="w-full h-9 rounded-md border border-input bg-background px-3 text-sm focus:outline-none focus:ring-1 focus:ring-ring"
        @blur="emailTouched = true"
        @keydown.enter.prevent="focusTextarea"
      />
      <p v-if="emailTouched && visitorEmail && !emailOk" class="text-xs text-destructive" role="alert">
        {{ $t('validation.invalidEmail') }}
      </p>
      <p v-if="emailNote.length" class="text-xs text-muted-foreground">
        <template v-for="(part, i) in emailNote" :key="i">
          <a v-if="part.href" :href="part.href" target="_blank" rel="noopener" class="underline">{{ part.text }}</a>
          <span v-else>{{ part.text }}</span>
        </template>
      </p>
    </div>
    <!-- Message Input -->
    <div
      :class="[askEmail ? 'p-2' : 'p-2 border-t', { 'ring-2 ring-primary ring-inset': dragging }]"
      @dragover.prevent="onDragOver"
      @dragleave="dragging = false"
      @drop.prevent="onDrop"
    >
      <!-- Unified Input Container -->
      <div
        class="border border-input rounded-lg bg-background transition-colors duration-150 focus-within:border-ring focus-within:ring-1 focus-within:ring-ring"
      >
        <!-- Textarea Container -->
        <div v-if="recording" class="p-2">
          <VoiceRecorder :t="tr" @send="(f) => queueFiles([f])" @close="recording = false" />
        </div>
        <div v-show="!recording" class="p-2">
          <Textarea
            v-model="newMessage"
            @keydown="handleKeydown"
            @paste="onPaste"
            @input="handleTyping"
            :aria-label="$t('globals.terms.typeMessage')"
            :placeholder="$t('globals.terms.typeMessage')"
            :disabled="isSending"
            maxlength="10000"
            class="w-full max-h-32 resize-none border-0 bg-transparent focus:ring-0 focus:outline-none focus-visible:ring-0 p-0 shadow-none"
            style="min-height: 20px; height: 20px"
            ref="messageInput"
          ></Textarea>
        </div>

        <!-- Actions and Send Button -->
        <div class="flex justify-between items-center px-2 pb-2">
          <!-- Message Input Actions (file upload + emoji) -->
          <MessageInputActions
            :fileUploadEnabled="config.features?.file_upload || false"
            :emojiEnabled="config.features?.emoji || false"
            :uploading="isUploading"
            :canUploadFiles="true"
            :disabled="isSending || recording"
            :t="tr"
            @fileUpload="handleFileUpload"
            @voice="recording = true"
            @emojiSelect="handleEmojiSelect"
          />

          <!-- Send Button -->
          <Button
            type="button"
            @click="sendMessage"
            :aria-label="$t('globals.messages.send')"
            size="sm"
            class="h-9 w-9 p-0 rounded-full disabled:opacity-50 disabled:cursor-not-allowed border-0"
            :disabled="!newMessage.trim() || isUploading || isSending || (askEmail && !emailOk)"
          >
            <ArrowUp class="w-4 h-4" aria-hidden="true" />
          </Button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, nextTick, watch, onMounted } from 'vue'
import { ArrowUp } from 'lucide-vue-next'
import { Button } from '@shared-ui/components/ui/button'
import ReplyButtons from './ReplyButtons.vue'
import { Textarea } from '@shared-ui/components/ui/textarea'
import { useWidgetStore } from '@widget/store/widget.js'
import { useChatStore } from '@widget/store/chat.js'
import { useUserStore } from '@widget/store/user.js'
import { handleHTTPError } from '@shared-ui/utils/http.js'
import { sendWidgetTyping } from '@widget/websocket.js'
import { useTypingIndicator } from '@shared-ui/composables/useTypingIndicator.js'
import MessageInputActions from './MessageInputActions.vue'
import UploadQueue from './UploadQueue.vue'
import VoiceRecorder from './VoiceRecorder.vue'
import { useUploads } from '@widget/media/useUploads.js'
import { useI18n } from 'vue-i18n'
import api, { saveSession } from '@widget/api/index.js'
import { inlineEmailField, noteParts, resolvePreChatForm, validEmail } from '@widget/utils/preChatForm.js'

import { useProactiveStore } from '@widget/store/proactive.js'
const proactive = useProactiveStore()
const emit = defineEmits(['error'])
const widgetStore = useWidgetStore()
const chatStore = useChatStore()
const userStore = useUserStore()
const messageInput = ref(null)
const draftKey = computed(
  () => chatStore.currentConversation?.uuid || proactive.pending?.id || 'new'
)
const newMessage = computed({
  get: () => chatStore.drafts[draftKey.value] || '',
  set: (value) => {
    chatStore.drafts[draftKey.value] = value
  }
})
const isUploading = ref(false)
const isSending = ref(false)
const config = computed(() => widgetStore.config)
const quickReplies = computed(() => {
  if (chatStore.currentConversation?.uuid) return []
  const audience = userStore.isVisitor ? config.value.visitors : config.value.users
  return audience?.quick_replies ?? []
})

const getTextareaEl = () =>
  messageInput.value?.$el?.querySelector?.('textarea') || messageInput.value?.$el

const focusTextarea = () => {
  nextTick(() => getTextareaEl()?.focus())
}

onMounted(() => {
  if (askEmail.value && !emailOk.value) nextTick(() => document.getElementById(emailInputId)?.focus())
  else focusTextarea()
})
watch(
  () => widgetStore.isOpen,
  (open) => {
    if (open) focusTextarea()
  }
)

// Setup typing indicator
const { startTyping, stopTyping } = useTypingIndicator((isTyping) => {
  if (chatStore.currentConversation?.uuid) {
    sendWidgetTyping(isTyping, chatStore.currentConversation.uuid)
  }
})

// Visitor email before the first message (Orchestero patch). The desk stores it on the visitor as given (unverified:
// a visitor is never merged into a signed-in account by this address; it becomes a verified contact only when they
// answer a reply mail from it).
const emailField = computed(() => inlineEmailField(config.value?.prechat_form, userStore.isVisitor) || {})
// set when the desk refused a new conversation without it (a visitor from before the email was asked)
const forceEmail = ref(false)
// a returning visitor who already chatted gave it with their first conversation (the desk keeps it on the visitor)
const askEmail = computed(
  () =>
    !!emailField.value.key &&
    !chatStore.currentConversation?.uuid &&
    (forceEmail.value || !(userStore.userSessionToken && (chatStore.conversations?.length || 0) > 0))
)
const emailInputId = 'kit-chat-email'
const visitorEmail = computed({
  get: () => chatStore.preChatDraft.fields?.email || '',
  set: (value) => {
    chatStore.preChatDraft.fields = { ...(chatStore.preChatDraft.fields || {}), email: value }
  }
})
const emailTouched = ref(false)
const emailOk = computed(() => validEmail(visitorEmail.value))
const emailNote = computed(() =>
  noteParts(resolvePreChatForm(config.value?.prechat_form || {}, userStore.isVisitor).title || '')
)

const initChatConversation = async (messageText) => {
  const payload = { message: messageText, ...proactive.replyPayload() }
  if (askEmail.value) payload.form_data = { email: visitorEmail.value.trim() }
  const resp = await api.initChatConversation(payload)
  const {
    conversation,
    session_token,
    user,
    messages,
    business_hours_id,
    working_hours_utc_offset
  } = resp.data.data
  conversation.business_hours_id = business_hours_id
  conversation.working_hours_utc_offset = working_hours_utc_offset

  if (!userStore.userSessionToken && session_token) {
    saveSession(session_token, user, userStore, true)
  }

  // Add the new conversation to the list
  chatStore.addConversationToList(conversation)

  // Update chat store with new conversation and messages.
  chatStore.setCurrentConversation(conversation)
  chatStore.replaceMessages(messages)
  proactive.replied()
}

const sendMessageToConversation = async (messageText, tempMessageID) => {
  const messageResp = await api.sendChatMessage(chatStore.currentConversation.uuid, {
    message: messageText
  })

  if (tempMessageID && messageResp.data.data) {
    chatStore.replaceMessage(
      chatStore.currentConversation.uuid,
      tempMessageID,
      messageResp.data.data
    )
  }
  if (messageResp.data.data) {
    chatStore.updateConversationListLastMessage(
      chatStore.currentConversation.uuid,
      messageResp.data.data
    )
  }
}

const sendMessage = async () => {
  // Empty or already sending?
  if (!newMessage.value.trim() || isSending.value) return
  if (askEmail.value && !emailOk.value) {
    emailTouched.value = true
    return
  }

  // Stop typing when sending message
  stopTyping()

  // Convert text to HTML.
  const messageText = newMessage.value.trim()

  // Clear input field immediately
  newMessage.value = ''

  // Add pending message before API call so we can remove it on failure.
  let tempMessageID = null
  if (chatStore.currentConversation?.uuid) {
    tempMessageID = chatStore.addPendingMessage(
      chatStore.currentConversation.uuid,
      messageText,
      userStore.isVisitor ? 'visitor' : 'contact',
      userStore.userID
    )
  }
  try {
    isSending.value = true
    if (!chatStore.currentConversation.uuid) {
      await initChatConversation(messageText)
    } else {
      await sendMessageToConversation(messageText, tempMessageID)
    }
    emit('error', '')
  } catch (error) {
    // Remove failed message if we have a temp ID.
    if (tempMessageID) {
      chatStore.removeMessage(chatStore.currentConversation.uuid, tempMessageID)
    }

    newMessage.value = messageText
    if (!chatStore.currentConversation?.uuid && emailField.value.key && !askEmail.value) forceEmail.value = true
    emit('error', handleHTTPError(error).message)
  } finally {
    isSending.value = false
    focusTextarea()
  }
}

const sendQuickReply = (reply) => {
  newMessage.value = reply
  sendMessage()
}

defineExpose({ sendQuickReply })

// Handle typing events
const handleTyping = () => {
  startTyping()
}

// Handle Enter vs Shift+Enter for new lines
const handleKeydown = (event) => {
  if (event.key === 'Enter' && !event.shiftKey) {
    event.preventDefault()
    sendMessage()
  }
}

// Attachments (Orchestero patch): photos are compressed in the browser, every file is size-checked with a clear
// message, uploads show progress, retry on a flaky network, can be cancelled, and a failed one keeps a Retry button.
const { t: i18nT, te } = useI18n()
const tr = (key, fallback, params) => (te(key) ? i18nT(key, params || {}) : fallback)
const recording = ref(false)
const dragging = ref(false)
const refused = ref([])
const author = () => (userStore.isVisitor ? 'visitor' : 'contact')

const uploads = useUploads({
  t: tr,
  upload: async (conversationUUID, file, onProgress, signal) => {
    const resp = await api.uploadMedia(conversationUUID, [file], { onProgress, signal })
    return resp.data.data
  },
  onStart: (item) => {
    if (item.pendingID) return
    item.pendingID = chatStore.addPendingMessage(item.conversationUUID, item.name, author(), userStore.userID, [item.file])
    isUploading.value = true
  },
  onDone: (item, message) => {
    if (item.pendingID && message) chatStore.replaceMessage(item.conversationUUID, item.pendingID, message)
    // A conversation reload during the upload (the socket's resync right after a file started the conversation)
    // drops the pending bubble, so the replace above finds nothing: add the sent message (deduplicated by uuid).
    if (message) chatStore.addMessageToConversation(item.conversationUUID, message)
    if (message) chatStore.updateConversationListLastMessage(item.conversationUUID, message)
    item.pendingID = null
    isUploading.value = uploads.items.some((i) => i !== item && i.status === 'uploading')
  },
  onFail: (item) => {
    if (item.pendingID) chatStore.removeMessage(item.conversationUUID, item.pendingID)
    item.pendingID = null
    isUploading.value = uploads.items.some((i) => i !== item && i.status === 'uploading')
  }
})

// Attach and voice show before the first message too (Orchestero patch): a file sent first starts the conversation
// with the typed text, else with the file names ("Voice message" for a recording), then uploads into it.
const startConversationFor = async (files) => {
  if (askEmail.value && !emailOk.value) {
    emailTouched.value = true
    return null
  }
  const typed = newMessage.value.trim()
  const names = files.map((f) =>
    (f.type || '').startsWith('audio/') ? tr('media.voice.message', 'Voice message') : f.name || tr('media.file', 'File')
  )
  const text = (typed || names.join(', ')).slice(0, 1000)
  if (typed) newMessage.value = ''
  isSending.value = true
  try {
    await initChatConversation(text)
    emit('error', '')
  } catch (error) {
    if (typed) newMessage.value = typed
    emit('error', handleHTTPError(error).message)
    return null
  } finally {
    isSending.value = false
  }
  return chatStore.currentConversation?.uuid || null
}

const queueFiles = async (files) => {
  if (!files?.length) return
  if (!config.value.features?.file_upload) return
  if (isSending.value) return
  const uuid = chatStore.currentConversation?.uuid || (await startConversationFor(files))
  if (!uuid) return
  emit('error', '')
  refused.value = await uploads.add(uuid, files)
}

// File picker / camera
const handleFileUpload = (files) => queueFiles(Array.from(files))

// Paste a screenshot or a copied file into the message box.
const onPaste = (event) => {
  const files = Array.from(event.clipboardData?.files || [])
  if (files.length) {
    event.preventDefault()
    queueFiles(files)
  }
}

// Drag and drop onto the composer.
const onDragOver = (event) => {
  if (Array.from(event.dataTransfer?.types || []).includes('Files')) dragging.value = true
}
const onDrop = (event) => {
  dragging.value = false
  const files = Array.from(event.dataTransfer?.files || [])
  if (files.length) queueFiles(files)
}

// Handle emoji selection.
const handleEmojiSelect = (emoji) => {
  const textarea = getTextareaEl()
  if (textarea && textarea.selectionStart !== undefined) {
    // Insert emoji at cursor position
    const start = textarea.selectionStart
    const end = textarea.selectionEnd
    const before = newMessage.value.substring(0, start)
    const after = newMessage.value.substring(end)

    newMessage.value = before + emoji + after

    // Restore cursor position after emoji
    nextTick(() => {
      const newPos = start + emoji.length
      textarea.setSelectionRange(newPos, newPos)
      textarea.focus()
    })
  } else {
    // Fallback: append emoji
    newMessage.value += emoji
  }
}

// Auto-resize textarea on input.
watch(newMessage, () => {
  nextTick(() => {
    const textarea = getTextareaEl()
    if (!textarea) return
    textarea.style.height = '20px'
    textarea.style.height = Math.min(textarea.scrollHeight, 128) + 'px'
  })
})
</script>
