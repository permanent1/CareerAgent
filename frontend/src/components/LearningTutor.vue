<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { getSession, listSessions, sendTutor, startSession, type TutorHistory, type TutorThread, type TutorTurn } from '../api/learning'
import { formatJobDate, httpLink } from './jobPresentation'

const props = defineProps<{ skillId: string; csrf: string; external: boolean }>()
const thread = ref<TutorHistory>()
const sessions = ref<TutorThread[]>([])
const draft = ref('')
const depth = ref<NonNullable<TutorTurn['depth']>>('beginner')
const share = ref(false)
const busy = ref(false)
const error = ref('')

async function open(id?: string) {
  busy.value = true
  error.value = ''
  try {
    if (id) thread.value = await getSession(id)
    else {
      sessions.value = (await listSessions(props.skillId)).items
      if (sessions.value[0]) thread.value = await getSession(sessions.value[0].id)
    }
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '无法读取会话。'
  } finally { busy.value = false }
}

async function ask() {
  if (busy.value || draft.value.trim().length < 2) return
  busy.value = true
  error.value = ''
  try {
    const current = thread.value ?? await startSession(props.skillId, props.csrf)
    if (!thread.value) {
      sessions.value = [current, ...sessions.value]
      thread.value = { ...current, messages: [] }
    }
    const response = await sendTutor(current.id, { text: draft.value.trim(), depth: depth.value, expected_seq: current.last_seq,
      allow_external_model: props.external && share.value }, props.csrf)
    thread.value = response
    sessions.value = sessions.value.map(item => item.id === response.id ? response : item)
    draft.value = ''
    share.value = false
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '导师暂不可用。'
  } finally { busy.value = false }
}

async function loadOlder() {
  const current = thread.value
  const first = current?.messages[0]?.id
  if (!current || !first || first <= 1 || busy.value) return
  busy.value = true
  try {
    const older = await getSession(current.id, first)
    thread.value = { ...current, messages: [...older.messages, ...current.messages] }
  } catch (cause) { error.value = cause instanceof Error ? cause.message : '无法读取更早的会话。' }
  finally { busy.value = false }
}

onMounted(() => { void open() })
</script>

<template>
  <section class="tutor" aria-label="学习导师">
    <div class="study-actions">
      <label v-if="sessions.length">会话记录
        <select :value="thread?.id || ''" :disabled="busy" @change="open(($event.target as HTMLSelectElement).value)">
          <option value="" disabled>选择会话</option><option v-for="item in sessions" :key="item.id" :value="item.id">{{ formatJobDate(item.updated_at, true) }}</option>
        </select>
      </label>
      <button v-if="thread" type="button" class="job-control" :disabled="busy" @click="thread = undefined; draft = ''">打开新会话</button>
    </div>
    <p v-if="error" role="alert" class="account-error">{{ error }} <button type="button" class="job-link" @click="open(thread?.id)">重新读取</button></p>
    <button v-if="(thread?.messages[0]?.id || 0) > 1" type="button" :disabled="busy" class="job-link" @click="loadOlder">载入更早消息</button>
    <ol v-if="thread?.messages.length" class="tutor-messages" aria-label="导师消息" aria-live="polite">
      <li v-for="item in thread.messages" :key="item.id" :data-role="item.role">
        <strong>{{ item.role === 'assistant' ? '导师 · 辅助学习' : '我' }}</strong>
        <p>{{ item.content }}</p>
        <div v-if="item.citations.length" class="study-actions">
          <a v-for="source in item.citations" :key="source.id" class="job-link" :href="httpLink(source.url)" target="_blank" rel="noopener noreferrer">{{ source.title }}</a>
        </div>
      </li>
    </ol>
    <form class="study-stack" @submit.prevent="ask">
      <label>讲解深度<select v-model="depth"><option value="beginner">入门</option><option value="principles">原理</option><option value="practice">工程实操</option></select></label>
      <label>向导师提问<textarea v-model="draft" rows="3" maxlength="1000" placeholder="例如：可以用一次实操验证吗？" required /></label>
      <label v-if="external" class="study-check"><input v-model="share" type="checkbox" />允许把本轮问题发送给配置的模型以选择讲解侧重点</label>
      <button type="submit" class="job-control primary-control" :disabled="busy || draft.trim().length < 2">{{ busy ? '处理中…' : '提问' }}</button>
    </form>
  </section>
</template>

<style scoped>
.tutor { display: grid; gap: 12px; }
.tutor-messages { display: grid; gap: 8px; max-height: 430px; overflow-y: auto; }
.tutor-messages li { padding: 9px 12px; border: 1px solid var(--border); border-radius: 4px; }
.tutor-messages li[data-role='assistant'] { background: var(--subtle); }
.tutor-messages p { margin: 4px 0; white-space: pre-line; overflow-wrap: anywhere; }
.tutor form { max-width: 700px; }
</style>
