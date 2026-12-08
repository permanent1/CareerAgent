<script setup lang="ts">
import CloseButton from './CloseButton.vue'
import { nextTick, ref } from 'vue'
import { sendFeedback, type FeedbackInput } from '../api/operations'
import { account } from '../stores/session'

const props = defineProps<{ target: FeedbackInput['target_type']; id?: string; label?: string }>()
const dialog = ref<HTMLDialogElement>()
const category = ref<FeedbackInput['category']>('incorrect')
const message = ref('')
const error = ref('')
const submitted = ref(false)
const busy = ref(false)

async function open() {
  error.value = ''
  message.value = ''
  category.value = props.target === 'job' ? 'incorrect' : 'quality'
  submitted.value = false
  await nextTick()
  dialog.value?.showModal()
}

async function submit() {
  if (!account.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    await sendFeedback({ target_type: props.target, target_id: props.id, category: category.value, message: message.value }, account.value.csrf_token)
    message.value = ''
    submitted.value = true
  } catch (cause) { error.value = cause instanceof Error ? cause.message : '提交失败，请重试。' }
  finally { busy.value = false }
}
</script>

<template>
  <button v-if="account" type="button" class="job-link" @click="open">{{ label || '提交反馈' }}</button>
  <dialog v-if="account" ref="dialog" class="ops-dialog console-panel" aria-label="提交反馈">
    <header class="panel-header study-actions"><h2>{{ label || '提交反馈' }}</h2><CloseButton @click="dialog?.close()" /></header>
    <form class="study-body study-stack" @submit.prevent="submit">
      <div v-if="submitted" class="study-stack">
        <p role="status">反馈已提交。可在个人中心查看处理进度。</p>
        <RouterLink class="job-link" to="/settings#feedback" @click="dialog?.close()">我的反馈</RouterLink>
      </div>
      <template v-else>
        <label>反馈类型<select v-model="category"><option value="incorrect">信息不准确</option><option value="invalid">失效或无法访问</option><option value="quality">内容质量</option><option value="other">其他</option></select></label>
        <label>反馈内容<textarea v-model="message" rows="4" required minlength="2" maxlength="1500" placeholder="请描述问题，避免填写个人敏感信息" /></label>
        <p v-if="error" class="account-error" role="alert">{{ error }}</p>
        <button type="submit" class="job-control primary-control" :disabled="busy">提交反馈</button>
      </template>
    </form>
  </dialog>
</template>
