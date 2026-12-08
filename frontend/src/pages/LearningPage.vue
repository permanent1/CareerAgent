<script setup lang="ts">
import { NSelect } from 'naive-ui'
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { getJob, getJobs, type JobSummary } from '../api/jobs'
import { getCatalog, getGraph, getSkill, type LearningTarget, type Skill, type SkillDetail, type SkillGraph } from '../api/learning'
import LearningDetail from '../components/LearningDetail.vue'
import LearningGraph from '../components/LearningGraph.vue'
import LearningPlans from '../components/LearningPlans.vue'
import { account } from '../stores/session'

const route = useRoute()
const csrf = computed(() => account.value?.csrf_token ?? '')
const admin = computed(() => account.value?.role === 'admin')
const graph = ref<SkillGraph>()
const detail = ref<SkillDetail>()
const catalog = ref<Skill[]>([])
const jobs = ref<JobSummary[]>([])
const applied = ref<LearningTarget>()
const mode = ref<'direction' | 'jobs' | 'report' | 'saved'>('direction')
const direction = ref<NonNullable<LearningTarget['direction']>>('backend')
const jobIds = ref<string[]>([])
const selected = ref('')
const refresh = ref(0)
const graphLoading = ref(false)
const detailLoading = ref(false)
const error = ref('')
const detailError = ref('')
const region = ref<HTMLElement>()
const uuidPattern = /^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i
let revision = 0
let graphRevision = 0
let skillRevision = 0

const directions = { backend: '后端开发', frontend: '前端开发', data: '数据工程', agent: '大模型应用', infrastructure: '基础设施与运维' }
function queryId(value: unknown) { return typeof value === 'string' && uuidPattern.test(value) ? value : undefined }
const reportId = computed(() => queryId(route.query.report))
const linkedJob = computed(() => queryId(route.query.job))
const linkedSnapshot = computed(() => queryId(route.query.snapshot))
const listedJobs = computed(() => jobs.value.map(job => ({ value: job.id, label: `${job.company_name || '企业未注明'} · ${job.title}` })))
const listedSkills = computed(() => catalog.value.map(skill => ({ value: skill.id, label: `${skill.name} · ${skill.category}` })))
const selectedNode = computed(() => graph.value?.nodes.find(node => node.id === selected.value))
const canGenerate = computed(() => graph.value?.nodes.length ? applied.value : undefined)

function buildTarget(): LearningTarget | undefined {
  if (mode.value === 'saved') return { saved_jobs: true }
  if (mode.value === 'report' && reportId.value) return { report_id: reportId.value, saved_jobs: false }
  if (mode.value === 'jobs') {
    if (!jobIds.value.length || jobIds.value.length > 20) return undefined
    const usePinned = jobIds.value.length === 1 && jobIds.value[0] === linkedJob.value
    return { job_ids: jobIds.value, snapshot_id: usePinned ? linkedSnapshot.value : undefined, saved_jobs: false }
  }
  return { direction: direction.value, saved_jobs: false }
}

async function readSkill(id: string, scroll = false) {
  if (!id || !csrf.value) return
  const attempt = ++skillRevision
  selected.value = id
  if (detail.value?.id !== id) detail.value = undefined
  detailError.value = ''
  detailLoading.value = true
  try {
    const result = await getSkill(id)
    if (attempt !== skillRevision) return
    detail.value = result
    if (scroll) {
      await nextTick()
      region.value?.scrollIntoView({ block: 'start' })
    }
  } catch (cause) {
    if (attempt === skillRevision) detailError.value = cause instanceof Error ? cause.message : '无法读取知识详情。'
  } finally {
    if (attempt === skillRevision) detailLoading.value = false
  }
}

async function draw() {
  const target = buildTarget()
  const token = csrf.value
  if (!target || !token) return
  const attempt = ++graphRevision
  graphLoading.value = true
  error.value = ''
  try {
    const result = await getGraph(target, token)
    if (attempt !== graphRevision) return
    graph.value = result
    applied.value = target
    const candidate = result.nodes.find(item => item.id === selected.value)?.id ?? result.nodes.find(item => item.origin === 'required')?.id ?? result.nodes[0]?.id
    if (candidate) void readSkill(candidate)
  } catch (cause) {
    if (attempt === graphRevision) error.value = cause instanceof Error ? cause.message : '无法获取学习图谱。'
  } finally {
    if (attempt === graphRevision) graphLoading.value = false
  }
}

async function setup() {
  const version = ++revision
  graphRevision++
  skillRevision++
  graph.value = detail.value = applied.value = undefined
  graphLoading.value = detailLoading.value = false
  selected.value = ''
  catalog.value = []
  jobs.value = []
  const token = csrf.value
  if (!token) return
  mode.value = reportId.value ? 'report' : linkedJob.value ? 'jobs' : route.query.saved === '1' ? 'saved' : 'direction'
  jobIds.value = linkedJob.value ? [linkedJob.value] : []
  void draw()
  try {
    const [skills, results] = await Promise.all([getCatalog(), getJobs({ q: '', scope: 'all', view: 'all', sort: 'verified', page: 1, page_size: 50 }, token)])
    if (version !== revision) return
    catalog.value = skills.items
    jobs.value = results.items
    const id = linkedJob.value
    if (id && !jobs.value.some(item => item.id === id)) {
      const item = await getJob(id, token)
      if (version === revision) jobs.value = [item, ...jobs.value]
    }
  } catch (cause) {
    if (version === revision && !error.value) error.value = cause instanceof Error ? cause.message : '无法加载学习选项。'
  }
}

async function taxonomyChanged() {
  const version = revision
  try {
    const result = await getCatalog()
    if (version === revision) catalog.value = result.items
  } finally {
    if (version === revision) void draw()
  }
}

function detailChanged() {
  if (selected.value) void readSkill(selected.value)
  refresh.value++
}

watch([csrf, reportId, linkedJob, linkedSnapshot, () => route.query.saved], () => { void setup() }, { immediate: true })
onBeforeUnmount(() => { revision++; graphRevision++; skillRevision++ })
</script>

<template>
  <div class="learning-page">
    <section class="console-panel" aria-labelledby="learning-heading">
      <header class="panel-header"><p class="eyebrow">BUILD YOUR NEXT SKILL</p><h1 id="learning-heading">岗位学习中心</h1><p class="page-description">从目标岗位出发，把技能差距转化为清晰、可执行的学习路径。</p></header>
      <div class="study-body study-stack">
        <form class="study-actions target-form" @submit.prevent="draw">
          <label>学习目标<select v-model="mode"><option value="direction">目标方向</option><option value="jobs">指定岗位</option><option value="saved">收藏岗位</option><option v-if="reportId" value="report">当前研究报告</option></select></label>
          <label v-if="mode === 'direction'">学习方向<select v-model="direction"><option v-for="(label, key) in directions" :key="key" :value="key">{{ label }}</option></select></label>
          <label v-else-if="mode === 'jobs'" class="catalog-picker">选择岗位<NSelect v-model:value="jobIds" aria-label="选择岗位" multiple filterable clearable placeholder="选择一个或多个岗位" :options="listedJobs" /></label>
          <button class="job-control primary-control" type="submit" :disabled="graphLoading || !buildTarget()">{{ graphLoading ? '读取中…' : '查看技能图谱' }}</button>
        </form>
        <p v-if="mode === 'jobs' && jobIds.length > 20" role="alert">每次最多比较 20 个岗位。</p>
        <p v-if="error" class="account-error" role="alert">{{ error }} <button class="job-link" type="button" @click="setup">重新读取</button></p>
      </div>
    </section>

    <section class="console-panel" aria-labelledby="skills-heading">
      <h2 id="skills-heading" class="panel-header">技能图谱</h2>
      <div class="study-body study-stack">
        <p v-if="graphLoading && !graph" role="status">正在读取技能与先修关系…</p>
        <template v-if="graph">
          <div v-if="graph.sources.length" class="study-actions"><span>纳入快照</span>
            <RouterLink v-for="item in graph.sources" :key="item.snapshot_id" class="job-link" :to="{ path: '/jobs', query: { job: item.job_id, snapshot: item.snapshot_id } }">{{ item.company }} · {{ item.title }}</RouterLink>
          </div>
          <LearningGraph :graph="graph" :selected="selected" @select="readSkill($event, true)" />
          <details v-if="graph.qualifications.length" class="study-card"><summary>查看学历、届别与经验条件</summary>
            <ul class="study-bullets"><li v-for="item in graph.qualifications" :key="item.evidence.evidence_id + item.evidence.excerpt">
              {{ item.label }} · {{ item.evidence.excerpt }} <RouterLink class="job-link" :to="{ path: '/jobs', query: { job: item.evidence.job_id, snapshot: item.evidence.snapshot_id } }">查看原文</RouterLink>
            </li></ul>
          </details>
        </template>
      </div>
    </section>

    <section ref="region" class="console-panel" aria-labelledby="knowledge-heading">
      <h2 id="knowledge-heading" class="panel-header">知识详情</h2>
      <div class="study-body study-stack">
        <div v-if="listedSkills.length" class="catalog-picker">查找知识点
          <NSelect :value="selected || null" aria-label="查找知识点" filterable placeholder="按名称或类别查找" :options="listedSkills" @update:value="readSkill($event)" />
        </div>
        <p v-if="detailLoading" role="status">正在读取知识点…</p>
        <p v-if="detailError" class="account-error" role="alert">{{ detailError }} <button class="job-link" type="button" @click="readSkill(selected)">重试</button></p>
        <LearningDetail v-if="detail" :key="detail.id" :detail="detail" :node="selectedNode" :catalog="catalog" :csrf="csrf" :admin="admin"
          @select="readSkill($event, true)" @refresh="detailChanged" @taxonomy="taxonomyChanged" />
        <p v-else-if="!detailLoading && !detailError">选择技能，查看原文依据、实操和学习资料。</p>
      </div>
    </section>

    <LearningPlans :csrf="csrf" :target="canGenerate" :refresh-key="refresh" @select="readSkill($event, true)" @progress="selected && readSkill(selected)" />
  </div>
</template>

<style scoped>
.learning-page { min-width: 0; display: grid; grid-template-columns: minmax(0, 1fr); gap: 14px; }
.learning-page section { min-width: 0; scroll-margin-top: 65px; }
.catalog-picker { min-width: 0; width: min(100%, 460px); }
.target-form { align-items: end; }
.learning-page { gap: 16px; }
.learning-page > section:first-child > header { padding: 14px; }
.learning-page h1 { font-size: 21px; margin-block: 6px 10px; }
.learning-page > section:first-child .study-body { padding-top: 0; }
.learning-page :deep(.study-card) { border-radius: 14px; padding: 14px; }
.learning-page :deep(.study-stack) { gap: 12px; }
.learning-page :deep(input:not([type='checkbox'])), .learning-page :deep(select), .learning-page :deep(textarea) { border-radius: 10px; padding: 6px 9px; }
.learning-page :deep(h3), .learning-page :deep(h4) { color: #20344e; }
.learning-page :deep(.vue-flow) { border-radius: 14px; background: #f8faff; }
</style>
