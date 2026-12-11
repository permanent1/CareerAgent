<script setup lang="ts">
import { NSelect } from 'naive-ui'
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ApiError } from '../api/client'
import { deployedPath } from '../deployment'
import { getJob, getJobs, type JobSummary } from '../api/jobs'
import {
  askJobQuestion, cancelResearchRun, createResearchRun, getResearchReport, getResearchRun,
  getResearchSources, listResearchRuns, researchOptions, retryResearchRun,
  type QuickAnswer, type ResearchEvent, type ResearchReport, type ResearchRequest, type ResearchRun, type ResearchSource,
} from '../api/research'
import { formatJobDate } from '../components/jobPresentation'
import ResearchReportView from '../components/ResearchReportView.vue'
import ResearchRoute from '../components/ResearchRoute.vue'
import { account } from '../stores/session'

const route = useRoute()
const router = useRouter()
const diagnostic = ref(false)
const modelAvailable = ref(false)
const autonomousAvailable = ref(false)
const webAvailable = ref(false)
const sampleLimit = ref(20)
const current = ref<ResearchRun>()
const runs = ref<ResearchRun[]>([])
const events = ref<ResearchEvent[]>([])
const report = ref<ResearchReport>()
const partial = ref<ResearchSource[]>([])
const answer = ref<QuickAnswer>()
const jobs = ref<JobSummary[]>([])
const question = ref('')
const employerNames = ref('')
const keyword = ref('')
const city = ref('')
const jobIds = ref<string[]>([])
const quickId = ref('')
const includeProfile = ref(false)
const allowModel = ref(false)
const allowAgents = ref(false)
const allowWeb = ref(false)
const requestedOutput = ref<NonNullable<ResearchRequest['requested_output']>>('career_report')
const scope = ref<NonNullable<ResearchRequest['scope']>>('all')
const mode = ref<'deep' | 'quick'>('deep')
const loading = ref(false)
const submitting = ref(false)
const resultLoading = ref(false)
const reconnecting = ref(false)
const error = ref('')
const apiError = ref('')
let source: EventSource | undefined
let pendingKey: { fingerprint: string; key: string } | undefined
let revision = 0
let resultRevision = 0

const statuses: Record<ResearchRun['status'], string> = {
  queued: '排队中', running: '运行中', awaiting_input: '等待输入', recovery_pending: '等待恢复',
  succeeded: '已完成', failed: '已失败', cancelled: '已取消', budget_exceeded: '预算已用完',
}
const resultErrors: Record<string, string> = {
  RUN_TIMEOUT: '运行超时，可以缩小岗位范围后重试。',
  RESEARCH_NO_EVIDENCE: '当前条件下没有可引用的岗位原文。',
  RESEARCH_SOURCE_UNAVAILABLE: '部分岗位来源已不可访问。',
  RESEARCH_EVIDENCE_UNAVAILABLE: '部分引用已不可访问。',
  RESEARCH_TOOL_TIMEOUT: '岗位工具响应超时。',
  RESEARCH_TOOL_BUDGET_EXCEEDED: '本次已达到工具调用上限。',
  MODEL_BUDGET_EXCEEDED: '本次已达到模型预算。',
}
const terminal = new Set<ResearchRun['status']>(['succeeded', 'failed', 'cancelled', 'budget_exceeded'])
const eventNames = [
  'run_queued', 'run_started', 'run_resumed', 'run_recovery_pending', 'run_cancel_requested',
  'task_started', 'task_completed', 'task_failed', 'task_cancelled',
  'run_succeeded', 'run_failed', 'run_cancelled', 'run_budget_exceeded',
]
const canCancel = computed(() => current.value && !terminal.has(current.value.status) && !current.value.cancel_requested_at)
const companyInput = computed(() => [...new Set(employerNames.value.split(/[、，,\n]+/).map(item => item.trim()).filter(Boolean))])
const jobOptions = computed(() => jobs.value.map(item => ({ value: item.id, label: `${item.company_name || '企业未注明'} · ${item.title}` })))
const validInput = computed(() => question.value.trim().length >= 5 && (mode.value === 'quick'
  ? !!quickId.value
  : jobIds.value.length <= sampleLimit.value && (jobIds.value.length > 0 || companyInput.value.length <= 8)))

function message(cause: unknown) {
  return cause instanceof Error ? cause.message : '连接失败，请重试。'
}

function updateRun(run: ResearchRun) {
  const existing = runs.value.some(item => item.run_id === run.run_id)
  runs.value = existing ? runs.value.map(item => item.run_id === run.run_id ? run : item) : [run, ...runs.value]
  if (current.value?.run_id === run.run_id) current.value = run
}

function close() {
  source?.close()
  source = undefined
  reconnecting.value = false
}

async function loadResult(run: ResearchRun) {
  if (run.kind !== 'research') return
  const version = ++resultRevision
  resultLoading.value = true
  apiError.value = ''
  try {
    const sample = await getResearchSources(run.run_id)
    if (version !== resultRevision) return
    partial.value = sample.items
    if (run.report_id || run.status === 'succeeded') {
      const document = await getResearchReport(run.run_id)
      if (version === resultRevision) report.value = document
    }
  } catch (cause) {
    if (version === resultRevision) apiError.value = message(cause)
  } finally {
    if (version === resultRevision) resultLoading.value = false
  }
}

function connect() {
  close()
  const run = current.value
  if (!run) return
  const id = run.run_id
  const position = events.value.at(-1)?.seq ?? 0
  if (terminal.has(run.status) && position >= run.last_event_id) return
  const connection = new EventSource(`${deployedPath(run.events_url)}?after=${position}`)
  source = connection
  connection.onopen = () => { if (source === connection) reconnecting.value = false }
  connection.onerror = () => {
    if (source !== connection) return
    reconnecting.value = true
    if (connection.readyState === EventSource.CLOSED) {
      error.value = '事件连接已关闭。'
      close()
    }
  }
  for (const type of eventNames) connection.addEventListener(type, (entry: MessageEvent<string>) => {
    if (source !== connection || current.value?.run_id !== id) return
    const event = JSON.parse(entry.data) as ResearchEvent
    if (event.run_id !== id || event.seq <= (events.value.at(-1)?.seq ?? 0)) return
    events.value.push(event)
    if (event.seq >= current.value.last_event_id) {
      updateRun({ ...current.value, status: event.status, last_event_id: event.seq, error_code: event.error_code ?? null })
    }
    if (event.stage === 'discovery' && type === 'task_completed' && !report.value && !answer.value) {
      void loadResult(current.value)
    }
    if (!terminal.has(event.status) || type !== `run_${event.status}`) return
    close()
    const version = revision
    void getResearchRun(id).then(latest => {
      if (revision !== version) return
      updateRun(latest)
      if (current.value?.run_id === id && !answer.value) void loadResult(latest)
    }).catch(() => {
      if (revision === version && current.value?.run_id === id) void loadResult(current.value)
    })
  })
}

function selectRun(run: ResearchRun) {
  current.value = run
  events.value = []
  report.value = undefined
  answer.value = undefined
  partial.value = []
  apiError.value = ''
  resultRevision++
  connect()
  void loadResult(run)
  if (route.query.run !== run.run_id) void router.replace({ query: { ...route.query, run: run.run_id } })
}

function chooseRun(event: Event) {
  const run = runs.value.find(item => item.run_id === (event.target as HTMLSelectElement).value)
  if (run) selectRun(run)
}

async function loadCatalogue(token: string, version: number) {
  try {
    // A deep link can point at a visible job outside the first page.
    const preferred = typeof route.query.job === 'string' ? route.query.job : ''
    const payload = await getJobs({ q: '', view: 'all', sort: 'verified', scope: 'all', page: 1, page_size: 50 }, token)
    if (version !== revision) return
    jobs.value = payload.items
    if (preferred && !jobs.value.some(item => item.id === preferred)) {
      const item = await getJob(preferred, token)
      if (version === revision) jobs.value = [item, ...jobs.value]
    }
    if (version === revision && preferred) {
      jobIds.value = [preferred]
      quickId.value = preferred
      if (route.query.mode === 'quick') mode.value = 'quick'
    }
  } catch {
    // Typed company and keyword filtering remains available without the job picker.
  }
}

async function load() {
  const version = ++revision
  resultRevision++
  close()
  current.value = undefined
  runs.value = []
  events.value = []
  report.value = undefined
  partial.value = []
  answer.value = undefined
  jobs.value = []
  jobIds.value = []
  quickId.value = ''
  question.value = ''
  employerNames.value = ''
  keyword.value = ''
  city.value = ''
  includeProfile.value = false
  allowModel.value = false
  allowAgents.value = false
  allowWeb.value = false
  error.value = apiError.value = ''
  pendingKey = undefined
  submitting.value = false
  resultLoading.value = false
  loading.value = true
  const token = account.value?.csrf_token
  if (token) void loadCatalogue(token, version)
  try {
    const [options, result] = await Promise.all([researchOptions(), listResearchRuns()])
    if (version !== revision) return
    diagnostic.value = options.runtime_check_enabled
    modelAvailable.value = options.model_planning_enabled ?? false
    autonomousAvailable.value = options.autonomous_agents_enabled ?? false
    webAvailable.value = options.web_tools_enabled ?? false
    sampleLimit.value = options.sample_limit ?? 20
    runs.value = result.items
    const linked = typeof route.query.run === 'string' ? route.query.run : ''
    const saved = runs.value.find(item => item.run_id === linked) ?? (linked ? await getResearchRun(linked) : runs.value[0])
    if (version === revision && saved && (linked || !route.query.job)) selectRun(saved)
  } catch (cause) {
    if (version === revision) error.value = message(cause)
  } finally {
    if (version === revision) loading.value = false
  }
}

async function submit(options: { check?: boolean; retry?: string } = {}) {
  const csrf = account.value?.csrf_token
  if (!csrf || submitting.value) return
  const version = revision
  submitting.value = true
  error.value = ''
  try {
    if (!options.check && !options.retry && mode.value === 'quick') {
      const response = await askJobQuestion(csrf, quickId.value, question.value)
      if (version !== revision) return
      close()
      resultRevision++
      resultLoading.value = false
      current.value = report.value = undefined
      events.value = []
      partial.value = []
      apiError.value = ''
      answer.value = response
      const query = { ...route.query }
      delete query.run
      void router.replace({ query })
      return
    }
    const input: ResearchRequest | { kind: 'runtime_check' } = options.check ? { kind: 'runtime_check' } : {
      kind: 'research', question: question.value.trim(), job_ids: jobIds.value,
      companies: jobIds.value.length ? [] : companyInput.value, keyword: jobIds.value.length ? null : keyword.value.trim() || null,
      city: jobIds.value.length ? null : city.value.trim() || null, scope: scope.value,
      include_profile: includeProfile.value, allow_external_model: allowModel.value, allow_model_synthesis: allowModel.value, requested_output: requestedOutput.value,
      allow_agent_reasoning: allowModel.value && allowAgents.value,
      allow_web_access: allowWeb.value,
    }
    const fingerprint = options.retry ? `retry:${options.retry}` : JSON.stringify(input)
    if (pendingKey?.fingerprint !== fingerprint) pendingKey = { fingerprint, key: crypto.randomUUID() }
    const accepted = options.retry ? await retryResearchRun(options.retry, csrf, pendingKey.key) : await createResearchRun(csrf, pendingKey.key, input)
    const run = await getResearchRun(accepted.run_id)
    if (version !== revision) return
    pendingKey = undefined
    updateRun(run)
    selectRun(run)
  } catch (cause) {
    if (revision !== version) return
    if (cause instanceof ApiError && [403, 404, 409, 422, 429].includes(cause.status)) pendingKey = undefined
    error.value = message(cause)
  } finally {
    if (revision === version) submitting.value = false
  }
}

async function cancel() {
  const csrf = account.value?.csrf_token
  const id = current.value?.run_id
  if (!id || !csrf || submitting.value) return
  const version = revision
  submitting.value = true
  error.value = ''
  try {
    const run = await cancelResearchRun(id, csrf)
    if (version === revision) updateRun(run)
  } catch (cause) {
    if (version === revision) error.value = message(cause)
  } finally {
    if (version === revision) submitting.value = false
  }
}

watch(() => account.value?.id, () => { void load() }, { immediate: true })
watch(allowModel, value => { if (!value) allowAgents.value = false })
onBeforeUnmount(() => { revision++; resultRevision++; close() })
</script>

<template>
  <div class="research-page">
    <ResearchRoute :events="events" :run="current" />
    <div class="research-workspace">
      <aside class="console-panel" aria-label="发起研究">
        <h1 class="panel-header">AI 求职研究</h1>
        <div class="research-controls">
          <div class="research-tabs" aria-label="研究方式">
            <button class="job-control" :aria-pressed="mode === 'deep'" type="button" @click="mode = 'deep'">深度研究</button>
            <button class="job-control" :aria-pressed="mode === 'quick'" type="button" @click="mode = 'quick'">岗位快答</button>
          </div>
          <form class="research-form" @submit.prevent="submit()">
            <label>研究问题
              <textarea v-model="question" required minlength="5" maxlength="4000" rows="4"
                :placeholder="mode === 'deep' ? '例：对比腾讯和字节跳动的岗位条件和技能共性' : '例：这个岗位要求什么学历和经验？'" />
            </label>
            <template v-if="mode === 'deep'">
              <div class="input-label">指定岗位
                <NSelect v-model:value="jobIds" aria-label="指定岗位" :options="jobOptions" multiple filterable clearable placeholder="可选，指定后只分析这些岗位" />
              </div>
              <template v-if="!jobIds.length">
                <label>企业<input v-model="employerNames" maxlength="400" placeholder="多个企业用顿号隔开" /></label>
                <div class="form-pair">
                  <label>检索词<input v-model="keyword" maxlength="100" placeholder="如 Python" /></label>
                  <label>城市<input v-model="city" maxlength="100" placeholder="可选" /></label>
                </div>
              </template>
              <div class="form-pair">
                <label>数据范围<select v-model="scope"><option value="all">公开及已收录岗位</option><option value="public">仅公开</option></select></label>
                <label>报告侧重点<select v-model="requestedOutput"><option value="career_report">投递决策与准备</option><option value="job_comparison">岗位对比与取舍</option><option value="skill_gap">证据缺口与行动</option></select></label>
              </div>
              <label class="check"><input v-model="includeProfile" type="checkbox" />结合我的档案，生成个人投递建议与证据缺口</label>
              <label v-if="modelAvailable" class="check"><input v-model="allowModel" type="checkbox" />允许 AI 分析本次问题与岗位原文证据</label>
              <label v-if="autonomousAvailable" class="check"><input v-model="allowAgents" :disabled="!allowModel" type="checkbox" />允许专业 Agent 自主协作</label>
              <p v-if="autonomousAvailable" class="form-help">专业 Agent 可将本次问题、岗位原文与证据发送给外部模型，交流分析结论并动态分工；个人档案匹配结果仅在本站处理。</p>
              <label v-if="webAvailable" class="check"><input v-model="allowWeb" type="checkbox" />允许在线检索公开资料</label>
              <p v-if="webAvailable" class="form-help">公开检索词与网页 URL 会发送给检索服务；在线资料单独标注来源和获取时间，需核实后使用。</p>
              <p class="form-help">档案在本站参与匹配，简历原文不发送给研究模型。未勾选档案时，只对比岗位；未授权 AI 时，提供本地对照与行动清单。</p>
              <p v-if="!validInput && (jobIds.length > sampleLimit || companyInput.length > 8)" role="alert">单次最多指定 {{ sampleLimit }} 个岗位或 8 家企业。</p>
            </template>
            <label v-else>选择岗位
              <select v-model="quickId" required><option value="" disabled>请选择</option><option v-for="job in jobOptions" :key="job.value" :value="job.value">{{ job.label }}</option></select>
            </label>
            <button class="job-control primary-control" type="submit" :disabled="!validInput || submitting || loading">{{ mode === 'deep' ? '发起研究' : '查看解读' }}</button>
          </form>
          <div class="run-picker">
            <label v-if="runs.length">运行记录
              <select :value="current?.run_id || ''" @change="chooseRun">
                <option value="" disabled>选择一条记录</option>
                <option v-for="run in runs" :key="run.run_id" :value="run.run_id">
                  {{ (run.question || '运行检查').slice(0, 24) }} · {{ statuses[run.status] }} · {{ formatJobDate(run.created_at, true) }}
                </option>
              </select>
            </label>
            <button v-if="diagnostic" class="job-link" :disabled="submitting || loading" type="button" @click="submit({ check: true })">启动运行检查</button>
          </div>
        </div>
      </aside>
      <section class="console-panel result-panel" aria-label="报告工作区">
        <h2 class="panel-header">研究报告</h2>
        <div class="research-controls">
          <p v-if="loading" role="status">正在读取运行记录…</p>
          <p v-if="error" class="account-error" role="alert">{{ error }}</p>
          <div v-if="current" class="run-toolbar">
            <p aria-live="polite"><strong>{{ statuses[current.status] }}</strong>
              <span v-if="current.error_code">{{ resultErrors[current.error_code] || current.error_code }}</span>
              <span v-if="reconnecting">正在重连事件流…</span>
            </p>
            <button v-if="canCancel" class="job-control" :disabled="submitting" type="button" @click="cancel">取消任务</button>
            <button v-else-if="current.kind === 'research' && terminal.has(current.status)" class="job-control" :disabled="submitting" type="button" @click="submit({ retry: current.run_id })">重新发起</button>
          </div>
          <p v-if="apiError" class="account-error" role="alert">{{ apiError }}</p>
          <p v-if="resultLoading && !report" role="status">正在读取研究材料…</p>
          <ResearchReportView :report="report" :answer="answer" :partial="partial" />
          <ol v-if="current?.kind === 'runtime_check'" class="run-events" aria-label="运行事件">
            <li v-for="event in events" :key="event.seq"><time :datetime="event.timestamp">{{ formatJobDate(event.timestamp, true) }}</time> {{ event.message }}</li>
          </ol>
          <p v-if="!current && !answer && !loading" class="report-empty">发起研究后，在这里查看样本、报告和引用。</p>
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped>
.research-page { display: grid; grid-template-columns: minmax(0, 1fr); min-width: 0; gap: 14px; }
.research-workspace { display: grid; align-items: start; grid-template-columns: minmax(235px, 320px) minmax(0, 1fr); gap: 14px; }
.research-workspace > * { min-width: 0; }
.research-controls, .research-form, .run-picker { display: grid; gap: 12px; }
.research-controls { padding: 14px; grid-template-columns: minmax(0, 1fr); }
.research-form label, .run-picker label, .input-label { display: grid; gap: 4px; font-size: 13px; }
.research-form input:not([type='checkbox']), .research-form textarea, .research-form select, .run-picker select {
  min-width: 0; width: 100%; border: 1px solid var(--border); border-radius: 4px; padding: 6px 8px; background: var(--surface); color: var(--ink);
}
.research-form textarea { resize: vertical; }
.research-form .check, .research-tabs, .run-toolbar { display: flex; align-items: center; gap: 8px; }
.research-tabs button[aria-pressed='true'] { border-color: var(--brand); color: var(--brand); }
.form-pair { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 7px; }
.run-toolbar { flex-wrap: wrap; justify-content: space-between; }
.run-toolbar p { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
.run-toolbar strong { color: var(--brand); }
.run-toolbar span, .run-events time, .report-empty { color: var(--secondary); }
.run-events li { padding: 8px 0; border-top: 1px solid var(--border); }
.run-picker { border-top: 1px solid var(--border); padding-top: 10px; }
.run-picker > button { justify-self: start; }
.research-workspace { grid-template-columns: minmax(270px, .7fr) minmax(0, 1.7fr); gap: 12px; }
.research-controls { padding: 16px; gap: 12px; }
.research-form { gap: 12px; }
.research-form textarea { border-radius: 12px; min-height: 100px; line-height: 1.6; }
.research-form input:not([type='checkbox']), .research-form select, .run-picker select { padding: 6px 9px; border-radius: 10px; }
.research-form > button { min-height: 34px; border-radius: 12px; }
.result-panel > .research-controls { padding: 18px; }
.result-panel { min-height: 500px; }
.run-toolbar { padding-bottom: 12px; border-bottom: 1px solid var(--border); }
@media (max-width: 850px) { .research-workspace { grid-template-columns: minmax(0, 1fr); } }
</style>
