<script setup lang="ts">
import CloseButton from './CloseButton.vue'
import { trackOfficialClick } from '../api/operations'
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { createApplication, stageLabels, updateApplication, type Application, type Stage } from '../api/jobActions'
import { getJob, getJobs, type JobSummary } from '../api/jobs'
import { formatJobDate, httpLink } from './jobPresentation'

const props = defineProps<{ item?: Application; jobId?: string; csrf: string }>()
const emit = defineEmits<{ saved: [item: Application]; close: [] }>()
const source = ref<'manual' | 'job'>(props.item?.job_id || props.jobId ? 'job' : 'manual')
const jobId = ref(props.item?.job_id || props.jobId || '')
const company = ref(props.item?.manual_company_name || '')
const title = ref(props.item?.manual_job_title || '')
const stage = ref<Stage>(props.item?.stage || 'preparing')
const date = ref(props.item?.applied_on || '')
const notes = ref(props.item?.notes || '')
const noteStage = ref<Stage>(stage.value)
const stageNotes = ref(Object.fromEntries(Object.entries(props.item?.stage_notes ?? {}).map(([key, value]) => [key, { ...value }])))
watch(noteStage, value => {
  stageNotes.value[value] ??= { knowledge_points: '', interview_questions: '', coding_questions: '', reflection: '' }
}, { immediate: true, flush: 'sync' })
const currentNotes = computed(() => stageNotes.value[noteStage.value]!)
const reason = ref('')
const nextAction = ref(props.item?.next_action_at ? toLocalInput(props.item.next_action_at) : '')
const jobs = ref<JobSummary[]>([])
const search = ref('')
const searching = ref(false)
const busy = ref(false)
const error = ref('')
const pickerError = ref(false)
const dialog = ref<HTMLDialogElement>()

function toLocalInput(value: string) {
  const parsed = new Date(value)
  return new Date(parsed.getTime() - parsed.getTimezoneOffset() * 60000).toISOString().slice(0, 16)
}

async function loadJobs() {
  if (searching.value) return
  searching.value = true
  pickerError.value = false
  try {
    const query = search.value.trim()
    const selected = jobs.value.find(item => item.id === jobId.value)
    const available = await getJobs({ view: 'all', scope: 'all', page: 1, page_size: 50, sort: 'verified', q: query }, props.csrf)
    jobs.value = available.items
    if (jobId.value && !jobs.value.some(item => item.id === jobId.value)) {
      jobs.value.unshift(selected ?? await getJob(jobId.value, props.csrf))
    }
  } catch { pickerError.value = true }
  finally { searching.value = false }
}

onMounted(() => {
  dialog.value?.showModal()
  if (!props.item && source.value === 'job') void loadJobs()
})
watch(source, value => { if (value === 'job' && !jobs.value.length) void loadJobs() })
watch(stage, (value, previous) => { if (noteStage.value === previous) noteStage.value = value })

async function save(archive?: boolean) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    const fields = { stage: stage.value, applied_on: date.value || null, notes: notes.value, stage_notes: stageNotes.value,
      next_action_at: nextAction.value ? new Date(nextAction.value).toISOString() : null }
    const record = props.item
      ? await updateApplication(props.item.id, archive === undefined ? { expected_version: props.item.version, ...fields,
        change_note: reason.value || undefined, ...(source.value === 'manual' ? { manual_company_name: company.value, manual_job_title: title.value } : {}) }
        : { expected_version: props.item.version, ...fields, is_archived: archive,
          change_note: reason.value || undefined }, props.csrf)
      : await createApplication({ ...fields, ...(source.value === 'job' ? { job_id: jobId.value } : { manual_company_name: company.value, manual_job_title: title.value }) }, props.csrf)
    emit('saved', record)
  } catch (cause) { error.value = cause instanceof Error ? cause.message : '保存失败，请重试。' }
  finally { busy.value = false }
}
</script>

<template>
  <dialog ref="dialog" class="application-dialog console-panel" aria-labelledby="application-dialog-heading" @cancel.prevent="emit('close')">
    <header class="panel-header study-actions"><h2 id="application-dialog-heading">{{ item ? '编辑投递记录' : '新增投递' }}</h2><CloseButton @click="emit('close')" /></header>
    <form class="study-body study-stack" @submit.prevent="save()">
      <p v-if="error" class="account-error" role="alert">{{ error }}</p>
      <label v-if="!item">记录来源<select v-model="source"><option value="manual">站外手动记录</option><option value="job">站内岗位</option></select></label>
      <div v-if="source === 'manual'" class="application-fields">
        <label>企业名称<input v-model="company" maxlength="200" required /></label>
        <label>职位名称<input v-model="title" maxlength="200" required /></label>
      </div>
      <div v-else-if="!item" class="study-stack">
        <div class="study-actions"><label>搜索岗位<input v-model="search" maxlength="100" placeholder="企业或岗位名称" @keydown.enter.prevent="loadJobs" /></label>
          <button type="button" class="job-control" :disabled="searching" @click="loadJobs">搜索</button></div>
        <label>站内岗位<select v-model="jobId" required><option value="" disabled>请选择</option>
          <option v-for="job in jobs" :key="job.id" :value="job.id">{{ job.company_name }} · {{ job.title }}</option></select></label>
        <small v-if="pickerError">岗位列表读取失败，请重试搜索。</small>
        <small v-else-if="!searching && !jobs.length">没有匹配的岗位。</small>
      </div>
      <div v-else class="study-actions">
        <RouterLink v-if="item.job" class="job-link" :to="{ path: '/jobs', query: { job: item.job_id } }">{{ item.job.company }} · {{ item.job.title }}</RouterLink>
        <span v-else>关联岗位目前不可见</span>
        <a v-if="item.job_id && httpLink(item.recruitment_url)" class="job-link" :href="httpLink(item.recruitment_url)" target="_blank" rel="noopener noreferrer" @click="trackOfficialClick(item.job_id)">前往官方投递</a>
      </div>
      <div class="application-fields">
        <label>投递阶段<select v-model="stage"><option v-for="(label, key) in stageLabels" :key="key" :value="key">{{ label }}</option></select></label>
        <label>实际投递日期<input v-model="date" type="date" /></label>
        <label>下次跟进<input v-model="nextAction" type="datetime-local" /></label>
      </div>
      <label>投递备注<textarea v-model="notes" rows="3" maxlength="3000" /></label>
      <fieldset class="stage-notes">
        <legend>阶段备注与复盘</legend>
        <label>备注所属阶段<select v-model="noteStage"><option v-for="(label, key) in stageLabels" :key="key" :value="key">{{ label }}</option></select></label>
        <p>分别记录各阶段的经历，可以随时返回之前的阶段补充。</p>
        <label>笔试知识点<textarea v-model="currentNotes.knowledge_points" rows="3" maxlength="10000" placeholder="例如：操作系统、计算机网络、数据库、选择题考点与错题" /></label>
        <label>面试问答<textarea v-model="currentNotes.interview_questions" rows="4" maxlength="10000" placeholder="记录轮次、面试官问到的八股、项目追问，以及自己的回答" /></label>
        <label>手撕代码题<textarea v-model="currentNotes.coding_questions" class="code-notes" rows="5" maxlength="10000" placeholder="记录题目、输入输出、解题思路、代码和复杂度，可直接粘贴代码" /></label>
        <label>复盘与待补充<textarea v-model="currentNotes.reflection" rows="3" maxlength="10000" placeholder="哪些问题没答好，下一轮需要准备什么" /></label>
      </fieldset>
      <label v-if="item && stage !== item.stage">阶段变更说明<input v-model="reason" maxlength="3000" /></label>
      <div class="study-actions"><button type="submit" class="job-control primary-control" :disabled="busy">保存记录</button>
        <button v-if="item" type="button" class="job-control" :disabled="busy" @click="save(!item.is_archived)">{{ item.is_archived ? '恢复记录' : '归档记录' }}</button></div>
      <details v-if="item?.history?.length" class="study-card"><summary>阶段历史</summary><ol class="study-bullets">
        <li v-for="event in item.history" :key="event.seq"><time :datetime="event.changed_at">{{ formatJobDate(event.changed_at, true) }}</time>
          · <template v-if="event.from_stage">{{ stageLabels[event.from_stage] }} → </template>{{ stageLabels[event.to_stage] }}<p v-if="event.note">{{ event.note }}</p>
        </li></ol></details>
    </form>
  </dialog>
</template>

<style scoped>
.application-dialog { position: fixed; inset: 0; width: min(660px, calc(100% - 24px)); max-height: calc(100dvh - 30px); margin: auto; color: var(--ink); }
.application-dialog::backdrop { background: rgba(23, 38, 63, .37); }
.application-dialog header { justify-content: space-between; }
.application-fields { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 150px), 1fr)); gap: 9px; }
.stage-notes { display: grid; gap: 12px; padding: 14px; border: 1px solid var(--border); border-radius: 4px; }
.stage-notes legend { padding-inline: 5px; font-weight: 650; }
.stage-notes p { color: var(--secondary); font-size: 12px; }
.code-notes { font-family: Consolas, monospace; tab-size: 4; }
</style>
