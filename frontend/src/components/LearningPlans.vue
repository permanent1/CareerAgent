<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { createPlan, getPlan, getPlans, regeneratePlan, saveProgress, updatePlan, type LearningTarget, type Plan, type PlanSummary } from '../api/learning'
import { formatJobDate } from './jobPresentation'

const props = defineProps<{ csrf: string; target?: LearningTarget; refreshKey: number }>()
const emit = defineEmits<{ select: [id: string]; progress: [] }>()
const list = ref<PlanSummary[]>([])
const selected = ref<Plan>()
const title = ref('岗位学习计划')
const weeklyHours = ref(5)
const end = ref(new Date(Date.now() + 28 * 86400000).toISOString().slice(0, 10))
const today = new Date().toISOString().slice(0, 10)
const includeProfile = ref(false)
const rebuilding = ref(false)
const order = ref<string[]>([])
const busy = ref(false)
const error = ref('')
const notice = ref('')
const planStatuses = { draft: '草稿', active: '已确认', archived: '已归档' }
const studyStates = { not_started: '未开始', in_progress: '学习中', completed: '已完成' }
const selectedItems = computed(() => {
  const items = new Map(selected.value?.items.map(item => [item.skill.id, item]))
  return order.value.map(id => items.get(id)).filter(item => !!item)
})
const edited = computed(() => selected.value?.items.map(item => item.skill.id).join() !== order.value.join())
const weekSummary = computed(() => {
  const byWeek = new Map<number, number>()
  for (const item of selected.value?.items ?? []) {
    if (item.progress.learning_status !== 'completed') byWeek.set(item.week, (byWeek.get(item.week) ?? 0) + item.estimated_minutes)
  }
  return [...byWeek.entries()]
})

async function perform(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = notice.value = ''
  try { await action() }
  catch (cause) { error.value = cause instanceof Error ? cause.message : '无法更新学习计划。' }
  finally { busy.value = false }
}

function show(value: Plan) {
  selected.value = value
  order.value = value.items.map(item => item.skill.id)
  rebuilding.value = false
  list.value = list.value.some(item => item.id === value.id) ? list.value.map(item => item.id === value.id ? value : item) : [value, ...list.value]
}

function open(id: string) { void perform(async () => { show(await getPlan(id)) }) }
function launch() {
  const target = props.target
  if (!target) return
  void perform(async () => {
    show(await createPlan({ ...target, title: title.value, weekly_minutes: Math.round(weeklyHours.value * 60), target_date: end.value, include_profile: includeProfile.value }, props.csrf))
    notice.value = '已生成草稿，可以调整任务并确认。'
  })
}

function move(index: number, offset: number) {
  const items = [...order.value]
  const [item] = items.splice(index, 1)
  items.splice(index + offset, 0, item!)
  order.value = items
}

function save(mode: 'order' | 'confirm' | 'archive') {
  const plan = selected.value
  if (!plan) return
  void perform(async () => {
    show(await updatePlan(plan.id, { expected_version: plan.version,
      order: mode === 'archive' ? undefined : order.value, confirm: mode === 'confirm', archive: mode === 'archive' }, props.csrf))
    notice.value = { order: '任务顺序已保存。', confirm: '计划已确认。', archive: '计划已归档。' }[mode]
  })
}

function rebuild() {
  const plan = selected.value
  if (!plan) return
  void perform(async () => {
    show(await regeneratePlan(plan.id, { expected_version: plan.version, confirmed: true,
      weekly_minutes: Math.round(weeklyHours.value * 60), target_date: end.value }, props.csrf))
    notice.value = '已生成新草稿。'
  })
}

function complete(item: Plan['items'][number]) {
  const plan = selected.value
  if (!plan) return
  void perform(async () => {
    await saveProgress(item.skill.id, { expected_version: item.progress.version ?? 0, learning_status: 'completed',
      notes: item.progress.notes, self_assessment: item.progress.self_assessment, allow_matching: item.progress.allow_matching }, props.csrf)
    show(await getPlan(plan.id))
    emit('progress')
  })
}

onMounted(() => {
  void perform(async () => {
    list.value = (await getPlans()).items
    if (list.value[0]) show(await getPlan(list.value[0].id))
  })
})

watch(() => props.refreshKey, () => {
  if (selected.value && !edited.value && !busy.value) open(selected.value.id)
})
</script>

<template>
  <section class="console-panel" aria-labelledby="learning-plan-heading">
    <h2 id="learning-plan-heading" class="panel-header">学习计划</h2>
    <div class="study-body study-stack">
      <form class="study-actions plan-form" @submit.prevent="launch">
        <label>计划名称<input v-model="title" required maxlength="100" /></label>
        <label>每周可学习（小时）<input v-model.number="weeklyHours" type="number" required min="0.5" max="40" step="0.5" /></label>
        <label>目标日期<input v-model="end" type="date" required :min="today" /></label>
        <label class="study-check"><input v-model="includeProfile" type="checkbox" />使用已授权的简历技能证据估算学时</label>
        <button type="submit" class="job-control primary-control" :disabled="busy || !target">生成学习计划</button>
      </form>
      <p v-if="notice" role="status" class="account-notice">{{ notice }}</p>
      <p v-if="error" role="alert" class="account-error">{{ error }} <button v-if="selected" class="job-link" type="button" @click="open(selected.id)">重新读取</button></p>
      <label v-if="list.length" class="plan-selector">历史学习计划
        <select :value="selected?.id || ''" @change="open(($event.target as HTMLSelectElement).value)">
          <option v-for="item in list" :key="item.id" :value="item.id">{{ item.title }} · {{ planStatuses[item.status] }} · {{ formatJobDate(item.created_at, true) }}</option>
        </select>
      </label>
      <template v-if="selected">
        <div class="study-card study-stack" aria-label="计划概览">
          <div class="study-actions"><strong>{{ selected.title }}</strong><span>{{ planStatuses[selected.status] }}</span><small>目标 {{ selected.target_date }} · 每周 {{ selected.weekly_minutes }} 分钟</small></div>
          <p>剩余建议学习 {{ selected.remaining_minutes }} 分钟，规划时间 {{ selected.weeks_available }} 周。</p>
          <p v-if="selected.over_budget" role="status">预计学时超出目标前的可用时间。</p>
          <div v-if="weekSummary.length" class="study-actions" aria-label="每周任务概览"><span v-for="[week, total] in weekSummary" :key="week" class="week-box">第 {{ week }} 周 · {{ total }} 分钟</span></div>
          <div v-if="selected.targets.length" class="study-actions">目标岗位
            <RouterLink v-for="job in selected.targets" :key="job.job_id" class="job-link" :to="{ path: '/jobs', query: { job: job.job_id, snapshot: job.snapshot_id } }">{{ job.company }} · {{ job.title }}</RouterLink>
          </div>
        </div>
        <ol aria-label="计划任务" class="plan-items">
          <li v-for="(item, index) in selectedItems" :key="item.skill.id">
            <div><button type="button" class="job-link" @click="emit('select', item.skill.id)">{{ item.skill.name }}</button>
              <p>{{ item.goals.join(' · ') }}</p><small>{{ studyStates[item.progress.learning_status ?? 'not_started'] }} · 建议 {{ item.estimated_minutes }} 分钟 · 第 {{ item.week }} 周</small>
              <details v-if="item.target_job_ids?.length">
                <summary>关联岗位</summary>
                <div class="study-actions"><RouterLink v-for="job in selected.targets.filter(target => item.target_job_ids?.includes(target.job_id))" :key="job.job_id" class="job-link" :to="{ path: '/jobs', query: { job: job.job_id, snapshot: job.snapshot_id } }">{{ job.company }} · {{ job.title }}</RouterLink></div>
              </details>
            </div>
            <div v-if="selected.status !== 'archived'" class="study-actions">
              <button v-if="item.progress.learning_status !== 'completed'" type="button" class="job-control" :disabled="busy || edited" @click="complete(item)">标为已完成</button>
              <button type="button" class="job-control" :aria-label="`上移 ${item.skill.name}`" :disabled="busy || index === 0" @click="move(index, -1)">上移</button>
              <button type="button" class="job-control" :aria-label="`下移 ${item.skill.name}`" :disabled="busy || index === order.length - 1" @click="move(index, 1)">下移</button>
              <button type="button" class="job-link" :aria-label="`移除 ${item.skill.name}`" :disabled="busy || order.length <= 1" @click="order = order.filter(id => id !== item.skill.id)">移除</button>
            </div>
          </li>
        </ol>
        <div class="study-actions">
          <button v-if="selected.status === 'draft'" type="button" class="job-control primary-control" :disabled="busy" @click="save('confirm')">确认计划</button>
          <button v-if="edited" type="button" class="job-control" :disabled="busy" @click="save('order')">保存调整</button>
          <button v-if="selected.status === 'active'" type="button" class="job-link" :disabled="busy" @click="save('archive')">归档计划</button>
          <button type="button" class="job-control" :disabled="busy" @click="rebuilding = !rebuilding">重新生成</button>
        </div>
        <div v-if="rebuilding" class="study-card study-actions">
          <p>按上方的周投入和目标日期生成新草稿，进度沿用已保存的学习记录。</p>
          <button type="button" class="job-control primary-control" :disabled="busy" @click="rebuild">确认生成新草稿</button>
        </div>
      </template>
    </div>
  </section>
</template>

<style scoped>
.plan-items { display: grid; gap: 8px; }
.plan-items li { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 10px; padding: 9px 12px; border: 1px solid var(--border); border-radius: 4px; }
.plan-items p, .plan-items small, .study-card small { color: var(--secondary); }
.plan-selector { max-width: 460px; }
.week-box { padding: 2px 7px; background: var(--subtle); border: 1px solid var(--border); border-radius: 4px; color: var(--secondary); }
</style>
