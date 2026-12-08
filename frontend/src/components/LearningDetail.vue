<script setup lang="ts">
import FeedbackDialog from './FeedbackDialog.vue'
import { NSelect } from 'naive-ui'
import { computed, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { editSkill, fileFeedback, listFeedback, resolveFeedback, saveProgress, submitPractice, type ProgressChange, type Skill, type SkillDetail, type SkillNode } from '../api/learning'
import type { components } from '../api/schema'
import { formatJobDate, httpLink } from './jobPresentation'
import LearningTutor from './LearningTutor.vue'

const props = defineProps<{ detail: SkillDetail; node?: SkillNode; catalog: Skill[]; csrf: string; admin: boolean }>()
const emit = defineEmits<{ select: [id: string]; refresh: []; taxonomy: [] }>()
const tab = ref<'guide' | 'tutor' | 'practice' | 'progress'>('guide')
const tabs = [{ id: 'guide', label: '知识与资源' }, { id: 'tutor', label: '学习导师' }, { id: 'practice', label: '基础练习' }, { id: 'progress', label: '学习记录' }] as const
const statuses = { not_started: '未开始', in_progress: '学习中', completed: '已完成' } as const
const labels = { required: 'JD 明确要求', preferred: 'JD 加分项', mentioned: 'JD 提及' }
const busy = ref(false)
const error = ref('')
const notice = ref('')
const feedback = ref('')
const aliasText = ref('')
const dependencyIds = ref<string[]>([])
const feedbackQueue = ref<components['schemas']['FeedbackTicket'][]>()
const answers = ref<Record<string, number | string>>({})
const editingRecord = ref(false)
const form = ref<ProgressChange>({ expected_version: 0, learning_status: 'not_started', notes: '', allow_matching: false })
const guide = computed(() => props.detail.guide)
const prerequisites = computed(() => props.catalog.filter(item => item.id !== props.detail.id).map(item => ({ label: item.name, value: item.id })))

watch(() => props.detail.progress, value => {
  if (editingRecord.value) return
  form.value = { expected_version: value.version ?? 0, learning_status: value.learning_status ?? 'not_started',
    self_assessment: value.self_assessment, notes: value.notes ?? '', allow_matching: value.allow_matching ?? false }
}, { immediate: true })
watch(() => props.detail.version, () => {
  aliasText.value = props.detail.aliases.join('、')
  dependencyIds.value = props.detail.prerequisites.map(item => item.id)
}, { immediate: true })

async function work(task: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = notice.value = ''
  try { await task() }
  catch (cause) { error.value = cause instanceof Error ? cause.message : '操作失败，请重试。' }
  finally { busy.value = false }
}

function save() {
  void work(async () => {
    await saveProgress(props.detail.id, form.value, props.csrf)
    editingRecord.value = false
    notice.value = '学习记录已保存。'
    emit('refresh')
  })
}

function grade(question: SkillDetail['questions'][number]) {
  void work(async () => {
    const value = answers.value[question.id]
    const result = await submitPractice(question.id, typeof value === 'number'
      ? { question_version: question.version, option: value }
      : { question_version: question.version, text: value || '' }, props.csrf)
    notice.value = result.feedback
    emit('refresh')
  })
}

function sendFeedback() {
  void work(async () => {
    await fileFeedback(props.detail.id, { message: feedback.value, evidence_id: props.node?.evidence[0]?.evidence_id }, props.csrf)
    feedback.value = ''
    notice.value = '已提交词典反馈。'
  })
}

function saveTaxonomy() {
  void work(async () => {
    await editSkill(props.detail.id, { expected_version: props.detail.version,
      aliases: aliasText.value.split(/[、，,\n]+/).map(item => item.trim()).filter(Boolean), prerequisites: dependencyIds.value }, props.csrf)
    notice.value = '词典已更新。'
    emit('taxonomy')
  })
}

function showFeedback() {
  void work(async () => { feedbackQueue.value = (await listFeedback(props.csrf)).items })
}

function dismissFeedback(id: string) {
  void work(async () => {
    await resolveFeedback(id, props.csrf)
    feedbackQueue.value = feedbackQueue.value?.filter(item => item.id !== id)
  })
}
</script>

<template>
  <div class="study-stack">
    <header class="study-actions skill-heading"><h3>{{ detail.name }}</h3><span>{{ detail.category }}</span>
      <span v-if="detail.aliases.length">别名 {{ detail.aliases.join('、') }}</span></header>
    <div class="study-actions study-tabs" aria-label="知识详情视图">
      <button v-for="item in tabs" :key="item.id" type="button" class="job-control" :aria-pressed="tab === item.id" @click="tab = item.id">{{ item.label }}</button>
    </div>
    <p v-if="notice" role="status" class="account-notice">{{ notice }}</p>
    <p v-if="error" role="alert" class="account-error">{{ error }} <button type="button" class="job-link" @click="editingRecord = false; emit('refresh')">重新读取</button></p>

    <template v-if="tab === 'guide'">
      <div v-if="node?.evidence.length" class="study-card">
        <h4>JD 原文依据</h4>
        <ul><li v-for="(item, index) in node.evidence" :key="`${item.evidence_id}-${index}`">
          <strong>{{ labels[item.origin] }}</strong> <RouterLink class="job-link" :to="{ path: '/jobs', query: { job: item.job_id, snapshot: item.snapshot_id } }">查看岗位快照</RouterLink>
          <blockquote>{{ item.excerpt }}</blockquote>
        </li></ul>
      </div>
      <div class="study-card study-stack">
        <div><h4>核心知识</h4><p>{{ guide.summary }}</p><p>{{ guide.analogy }}</p></div>
        <div v-if="detail.prerequisites.length"><h4>建议先修</h4><div class="study-actions"><button v-for="item in detail.prerequisites" :key="item.id" type="button" class="job-link" @click="emit('select', item.id)">{{ item.name }}</button></div></div>
        <div><h4>学习目标</h4><ul class="study-bullets"><li v-for="goal in guide.goals" :key="goal">{{ goal }}</li></ul></div>
        <div><h4>动手实操</h4><p>{{ guide.example }}</p></div>
        <div><h4>面试追问</h4><p>{{ guide.interview }}</p></div>
      </div>
      <div class="study-card"><h4>已审核学习资料</h4>
        <ul v-if="detail.resources.length"><li v-for="item in detail.resources" :key="item.id" class="resource-row">
          <a v-if="httpLink(item.url)" :href="httpLink(item.url)" target="_blank" rel="noopener noreferrer" class="job-link">{{ item.title }}</a>
          <small>{{ item.provider }} · 文档 · {{ item.language }} · 已审核 · {{ formatJobDate(item.last_checked_at) }}</small>
          <FeedbackDialog target="resource" :id="item.id" label="反馈资源" />
        </li></ul><p v-else>暂未收录已审核链接，可以先完成上方实操。</p>
      </div>
      <div v-if="detail.related_jobs.length" class="study-card"><h4>关联岗位</h4>
        <ul><li v-for="job in detail.related_jobs" :key="job.job_id"><RouterLink class="job-link" :to="{ path: '/jobs', query: { job: job.job_id, snapshot: job.snapshot_id } }">{{ job.company }} · {{ job.title }}</RouterLink></li></ul>
      </div>
      <details class="study-card"><summary>反馈技能映射</summary><form class="study-stack" @submit.prevent="sendFeedback">
        <label>反馈说明<textarea v-model="feedback" rows="2" maxlength="500" required minlength="5" /></label><button class="job-control" type="submit" :disabled="busy || feedback.trim().length < 5">提交反馈</button>
      </form></details>
      <details v-if="admin" class="study-card"><summary>管理技能词典</summary>
        <form class="study-stack" @submit.prevent="saveTaxonomy"><label>别名<input v-model="aliasText" maxlength="600" /></label>
          <div>前置知识<NSelect v-model:value="dependencyIds" multiple filterable clearable :options="prerequisites" /></div>
          <button class="job-control" type="submit" :disabled="busy">保存词典</button>
        </form>
        <button type="button" class="job-link" @click="showFeedback">读取待处理反馈</button>
        <ul v-if="feedbackQueue?.length"><li v-for="item in feedbackQueue" :key="item.id">{{ item.message }} <button class="job-link" type="button" @click="dismissFeedback(item.id)">标记已处理</button></li></ul>
        <p v-else-if="feedbackQueue">暂无待处理反馈。</p>
      </details>
    </template>
    <LearningTutor v-else-if="tab === 'tutor'" :skill-id="detail.id" :csrf="csrf" :external="detail.external_tutor" />
    <template v-else-if="tab === 'practice'">
      <p v-if="!detail.questions.length">暂无审核通过的题目，可先完成知识页实操。</p>
      <form v-for="question in detail.questions" :key="question.id" class="study-card study-stack" @submit.prevent="grade(question)">
        <fieldset class="study-stack"><legend>{{ question.prompt }}</legend>
          <template v-if="question.question_type === 'single_choice'">
            <label v-for="(option, index) in question.options" :key="option" class="study-check"><input v-model="answers[question.id]" type="radio" :name="question.id" :value="index" />{{ option }}</label>
          </template>
          <label v-else>简答<textarea v-model="answers[question.id]" rows="3" maxlength="2000" /></label>
        </fieldset>
        <button class="job-control" type="submit" :disabled="busy || answers[question.id] == null || answers[question.id] === ''">提交答案</button>
      </form>
      <div v-if="detail.recent_attempts.length" class="study-card"><h4>练习历史</h4>
        <ul><li v-for="item in detail.recent_attempts" :key="item.id" class="resource-row"><small>{{ formatJobDate(item.submitted_at, true) }}</small>
          <p>{{ item.feedback }}</p><p v-if="item.answer.text">作答 {{ item.answer.text }}</p>
        </li></ul>
      </div>
    </template>
    <form v-else class="study-stack record-form" @submit.prevent="save" @input="editingRecord = true">
      <div class="study-actions"><label>学习进度 <select v-model="form.learning_status"><option v-for="(label, key) in statuses" :key="key" :value="key">{{ label }}</option></select></label>
        <label>熟练程度 <select v-model="form.self_assessment"><option :value="null">未自评</option><option value="beginner">入门</option><option value="working">可独立使用</option><option value="proficient">熟练</option></select></label></div>
      <label>学习笔记<textarea v-model="form.notes" rows="4" maxlength="2000" /></label>
      <label class="study-check"><input v-model="form.allow_matching" type="checkbox" />允许自评或通过的练习参与岗位匹配</label>
      <p v-if="detail.progress.passed_practice">已通过本知识点的客观练习。</p>
      <button class="job-control primary-control" type="submit" :disabled="busy">保存学习记录</button>
    </form>
  </div>
</template>

<style scoped>
.skill-heading h3 { font-weight: 650; font-size: 15px; }
.skill-heading span, .resource-row small { color: var(--secondary); font-size: 12px; }
.study-tabs button[aria-pressed='true'] { color: var(--brand); border-color: var(--brand); }
.resource-row { padding: 5px 0; overflow-wrap: anywhere; }
.resource-row small { display: block; }
.record-form { max-width: 780px; }
fieldset legend { font-weight: 600; margin-bottom: 5px; }
</style>
