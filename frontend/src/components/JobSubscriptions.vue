<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { createSubscription, deleteSubscription, listSubscriptions, updateSubscription, type CreateSubscription, type Subscription } from '../api/jobActions'
import { categoryLabels } from './jobPresentation'

const props = defineProps<{ csrf: string }>()
const items = ref<Subscription[]>([])
const draft = ref({ company: '', city: '', skill: '', category: '', frequency: 'instant' as NonNullable<CreateSubscription['frequency']> })
const busy = ref(false)
const error = ref('')

async function work(task: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    await task()
    items.value = (await listSubscriptions()).items
  } catch (cause) { error.value = cause instanceof Error ? cause.message : '无法更新订阅。' }
  finally { busy.value = false }
}

function add() {
  void work(async () => {
    const d = draft.value
    await createSubscription({ company: d.company.trim() || null, city: d.city.trim() || null,
      skill: d.skill.trim() || null, category: d.category || null, frequency: d.frequency }, props.csrf)
    draft.value = { company: '', city: '', skill: '', category: '', frequency: 'instant' }
  })
}

function modify(row: Subscription, data: { frequency?: 'instant' | 'daily'; enabled?: boolean }) {
  void work(async () => { await updateSubscription(row.id, data, props.csrf) })
}

function describe(row: Subscription) {
  return row.name || (row.target_job_id ? row.job?.title || '岗位目前不可见' : [row.company, row.city, row.skill, row.category && (categoryLabels[row.category] || row.category)].filter(Boolean).join(' · '))
}

onMounted(() => { void work(async () => undefined) })
</script>

<template>
  <div class="study-stack">
    <p>订阅已核验来源的岗位新增、变更和关闭。每日通知在北京时间 9 点送达。</p>
    <form class="study-actions" @submit.prevent="add">
      <label>企业<input v-model="draft.company" maxlength="100" /></label><label>城市<input v-model="draft.city" maxlength="100" /></label>
      <label>技术栈<input v-model="draft.skill" maxlength="100" /></label>
      <label>岗位方向<select v-model="draft.category"><option value="">不限</option><option v-for="(label, category) in categoryLabels" :key="category" :value="category">{{ label }}</option></select></label>
      <label>通知频率<select v-model="draft.frequency"><option value="instant">有变化时</option><option value="daily">每天</option></select></label>
      <button type="submit" class="job-control primary-control" :disabled="busy || ![draft.company, draft.city, draft.skill, draft.category].some(value => value.trim())">新增订阅</button>
    </form>
    <p v-if="error" class="account-error" role="alert">{{ error }} <button class="job-link" type="button" @click="work(async () => undefined)">重试</button></p>
    <ul v-if="items.length" class="study-stack" aria-label="我的订阅"><li v-for="row in items" :key="row.id" class="study-actions study-card">
      <strong>{{ describe(row) }}</strong>
      <select :aria-label="`调整 ${describe(row)} 的通知频率`" :value="row.frequency" :disabled="busy" @change="modify(row, { frequency: ($event.target as HTMLSelectElement).value as 'instant' | 'daily' })"><option value="instant">有变化时</option><option value="daily">每天</option></select>
      <button type="button" class="job-control" :disabled="busy" @click="modify(row, { enabled: !row.enabled })">{{ row.enabled ? '暂停' : '启用' }}</button>
      <button type="button" class="job-link" :disabled="busy" @click="work(async () => { await deleteSubscription(row.id, csrf) })">退订</button>
    </li></ul>
    <p v-else-if="!busy">暂无订阅。</p>
  </div>
</template>

<style scoped>
form { align-items: end; }
li select { width: auto; }
</style>
