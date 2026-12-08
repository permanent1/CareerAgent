<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { actionState, createSubscription, deleteSubscription, setSaved } from '../api/jobActions'
import { account } from '../stores/session'

const props = defineProps<{ jobId: string; hideBookmark?: boolean }>()
const state = ref<Awaited<ReturnType<typeof actionState>>>()
const error = ref('')
const busy = ref(false)
let request = 0

async function refresh() {
  const version = ++request
  state.value = undefined
  error.value = ''
  if (!account.value) return
  try {
    const data = await actionState(props.jobId)
    if (version === request) state.value = data
  } catch (cause) {
    if (version === request) error.value = cause instanceof Error ? cause.message : '无法读取岗位操作。'
  }
}

async function change(action: 'save' | 'subscribe') {
  const csrf = account.value?.csrf_token
  const active = state.value
  if (busy.value || !csrf || !active) return
  const version = request
  busy.value = true
  error.value = ''
  try {
    if (action === 'save') {
      const data = await setSaved(props.jobId, !active.saved, csrf)
      if (version === request) state.value = data
    } else {
      if (active.subscription_id) await deleteSubscription(active.subscription_id, csrf)
      const data = active.subscription_id ? null : await createSubscription({ target_job_id: props.jobId, frequency: 'instant' }, csrf)
      if (version === request) state.value = { ...active, subscription_id: data?.id }
    }
  } catch (cause) {
    if (version === request) error.value = cause instanceof Error ? cause.message : '操作失败，请重试。'
  } finally { busy.value = false }
}

watch(() => [account.value?.id, props.jobId], () => { void refresh() }, { immediate: true })
onBeforeUnmount(() => { request++ })
</script>

<template>
  <div v-if="account" class="job-actions" aria-label="岗位操作">
    <template v-if="state">
      <button v-if="!hideBookmark" class="job-control" type="button" :aria-pressed="state.saved" :disabled="busy" @click="change('save')">{{ state.saved ? '取消收藏' : '收藏岗位' }}</button>
      <button v-if="state.can_subscribe" class="job-control" type="button" :aria-pressed="!!state.subscription_id" :disabled="busy" @click="change('subscribe')">{{ state.subscription_id ? '取消订阅' : '订阅岗位变化' }}</button>
      <RouterLink class="job-link" :to="{ path: '/applications', query: state.application_id ? { record: state.application_id } : { job: jobId } }">{{ state.application_id ? '查看投递记录' : '新增投递' }}</RouterLink>
    </template>
    <small v-if="error" role="alert">{{ error }} <button type="button" class="job-link" @click="refresh">重试</button></small>
  </div>
</template>

<style scoped>
.job-actions { display: flex; gap: 7px; align-items: center; flex-wrap: wrap; }
.job-actions small { color: var(--danger); }
</style>
