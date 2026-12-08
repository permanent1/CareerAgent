<script setup lang="ts">
import { ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { statusOfDeletion, type DeletionStatus } from '../api/operations'
import { formatJobDate } from '../components/jobPresentation'

const route = useRoute()
const item = ref<DeletionStatus>()
const error = ref('')
const pending = ref(false)
const receiptUrl = ref('')
const labels: Record<DeletionStatus['status'], string> = { pending: '等待清理', retrying: '自动重试中', completed: '个人数据已清理' }

async function refresh() {
  if (pending.value) return
  error.value = ''
  const [identifier, secret] = route.hash.slice(1).split('.')
  if (!identifier || !secret || !/^[0-9a-f-]{36}$/i.test(identifier) || !/^[a-z0-9_-]{43}$/i.test(secret)) {
    error.value = '请使用提交删除请求后获得的完整凭证链接。'
    return
  }
  pending.value = true
  receiptUrl.value = window.location.href
  try { item.value = await statusOfDeletion(identifier, secret) }
  catch (cause) { error.value = cause instanceof Error ? cause.message : '查询失败，请重试。' }
  finally { pending.value = false }
}

watch(() => route.hash, () => { item.value = undefined; void refresh() }, { immediate: true })
</script>

<template>
  <section class="console-panel">
    <header class="panel-header"><h1>账户删除进度</h1></header>
    <div class="study-body study-stack">
      <p v-if="error" class="account-error" role="alert">{{ error }}</p>
      <p v-if="item" role="status"><strong>{{ labels[item.status] }}</strong> · {{ formatJobDate(item.completed_at || item.created_at, true) }}</p>
      <p v-if="item?.status === 'retrying'">暂时无法完成全部清理，系统会继续重试。</p>
      <label v-if="receiptUrl">查询凭证链接<input :value="receiptUrl" readonly @focus="($event.target as HTMLInputElement).select()" /></label>
      <button type="button" class="job-control" :disabled="pending" @click="refresh">刷新清理状态</button>
    </div>
  </section>
</template>
