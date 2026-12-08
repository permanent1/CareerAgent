<script setup lang="ts">
import CloseButton from '../components/CloseButton.vue'
import { computed, ref } from 'vue'
import { useRoute } from 'vue-router'
import { audit, correctJob, dashboard, feedbackQueue, resources, reviewFeedback, reviewJob, reviewJobs, setResource, setSource, sources, type Audit, type Dashboard, type Feedback, type JobReview, type Resource, type Source } from '../api/operations'
import { editSkill, getCatalog, getSkill, listFeedback, resolveFeedback, type Skill } from '../api/learning'
import { formatJobDate, httpLink } from '../components/jobPresentation'
import { account } from '../stores/session'
import UserManagement from '../components/UserManagement.vue'

const route = useRoute()
const csrf = computed(() => account.value?.csrf_token ?? '')
const labels = { dashboard: '运行概览', users: '用户管理', sources: '数据源', jobs: '岗位审核', feedback: '用户反馈', curriculum: '技能与资源', audit: '审计日志' } as const
type Tab = keyof typeof labels
const tab = ref<Tab>('dashboard')
const overview = ref<Dashboard>()
const sourceList = ref<Source[]>([])
const jobList = ref<JobReview[]>([])
const feedback = ref<Feedback[]>([])
const resourceList = ref<Resource[]>([])
const auditRows = ref<Audit[]>([])
const skills = ref<Skill[]>([])
const skillFeedback = ref<Awaited<ReturnType<typeof listFeedback>>['items']>([])
const selectedSkill = ref('')
const query = ref('')
const offset = ref(0)
const editor = ref<HTMLDialogElement>()
const busy = ref(false)
const error = ref('')
const editError = ref('')
const reason = ref('')
const heading = ref('')
const title = ref('')
const location = ref('')
const url = ref('')
const aliases = ref('')
const prerequisites = ref<string[]>([])
const hidden = ref(false)
const sourceEnabled = ref(false)
const status = ref<'in_review' | 'resolved' | 'rejected'>('resolved')
const resourceState = ref<'approved' | 'disabled'>('approved')
const job = ref<JobReview>()
const evidenceReviews = ref<Record<string, 'approved' | 'rejected'>>({})
const mode = ref<'job' | 'source' | 'feedback' | 'resource' | 'skill' | 'skillFeedback'>()
let save: (() => Promise<unknown>) | undefined

const counts = computed(() => {
  const result = new Map<string, number>()
  for (const item of overview.value?.events ?? []) result.set(item.event_name, (result.get(item.event_name) ?? 0) + item.count)
  return [...result]
})
const eventLabels: Record<string, string> = {
  job_search: '岗位搜索', job_detail_viewed: '岗位详情浏览', job_saved: '新增收藏', official_application_clicked: '官方投递链接点击',
  research_started: '创建研究', report_saved: '保存报告', learning_plan_generated: '生成学习计划', learning_task_completed: '完成学习任务',
  subscription_inbox_opened: '打开通知中心', notification_marked_read: '标记通知已读',
}
const alertLabels: Record<string, string> = {
  RESEARCH_QUEUE_DELAYED: '有研究任务排队超过 5 分钟', SOURCE_SYNC_FAILED: '有数据源最近同步失败',
  ACCOUNT_CLEANUP_RETRYING: '有账户数据清理正在重试',
}
const stateLabels: Record<string, string> = { open: '待处理', in_review: '处理中', resolved: '已解决', rejected: '已关闭' }
const more = computed(() => ({ jobs: jobList.value.length, feedback: feedback.value.length, curriculum: resourceList.value.length, audit: auditRows.value.length }[tab.value as 'jobs' | 'feedback' | 'curriculum' | 'audit'] === 40))

async function work(task: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try { await task() }
  catch (cause) { error.value = cause instanceof Error ? cause.message : '请求失败，请重试。' }
  finally { busy.value = false }
}

async function load() {
  if (tab.value === 'dashboard') overview.value = await dashboard()
  if (tab.value === 'sources') sourceList.value = (await sources()).items
  if (tab.value === 'jobs') jobList.value = (await reviewJobs(query.value, offset.value)).items
  if (tab.value === 'feedback') feedback.value = (await feedbackQueue(offset.value)).items
  if (tab.value === 'curriculum') {
    const [list, catalog, queue] = await Promise.all([resources(offset.value), getCatalog(), listFeedback(csrf.value)])
    resourceList.value = list.items
    skills.value = catalog.items
    skillFeedback.value = queue.items
  }
  if (tab.value === 'audit') auditRows.value = (await audit(offset.value)).items
}

function choose(value: Tab) {
  tab.value = value
  offset.value = 0
  void work(load)
}

function open(value: NonNullable<typeof mode.value>, text: string, action: () => Promise<unknown>) {
  reason.value = ''
  editError.value = ''
  mode.value = value
  heading.value = text
  save = action
  editor.value?.showModal()
}

function editJob(id: string) {
  void work(async () => {
    const item = await reviewJob(id)
    job.value = item
    evidenceReviews.value = {}
    title.value = item.title
    location.value = item.location || ''
    hidden.value = item.hidden
    open('job', '岗位证据审核', () => correctJob(id, {
      expected_snapshot_id: item.snapshot_id, title: title.value || null, location: location.value || null,
      hidden: hidden.value, reason: reason.value, evidence_reviews: evidenceReviews.value,
    }, csrf.value))
  })
}

function editSource(item: Source) {
  sourceEnabled.value = !item.enabled
  open('source', item.name, () => setSource(item.id, { enabled: sourceEnabled.value, reason: reason.value }, csrf.value))
}

function handleFeedback(item: Feedback) {
  status.value = 'resolved'
  open('feedback', '处理反馈', () => reviewFeedback(item.id, { status: status.value, reason: reason.value }, csrf.value))
}

function editResource(item: Resource) {
  title.value = item.title
  url.value = item.url
  resourceState.value = item.review_status === 'approved' ? 'approved' : 'disabled'
  open('resource', '维护学习资源', () => setResource(item.id, {
    title: title.value || null, url: url.value || null, status: resourceState.value, reason: reason.value,
  }, csrf.value))
}

function editDictionary() {
  void work(async () => {
    const item = await getSkill(selectedSkill.value)
    aliases.value = item.aliases.join('，')
    prerequisites.value = item.prerequisites.map(entry => entry.id)
    open('skill', item.name, () => editSkill(item.id, {
      expected_version: item.version, aliases: aliases.value.split(/[，,]/).map(term => term.trim()).filter(Boolean),
      prerequisites: prerequisites.value, reason: reason.value,
    }, csrf.value))
  })
}

async function confirmEdit() {
  if (!save || busy.value) return
  busy.value = true
  editError.value = ''
  try { await save(); editor.value?.close(); await load() }
  catch (cause) { editError.value = cause instanceof Error ? cause.message : '保存失败，请重试。' }
  finally { busy.value = false }
}

const initialJob = typeof route.query.job === 'string' ? route.query.job : ''
if (initialJob) {
  tab.value = 'jobs'
  void work(load).then(() => editJob(initialJob))
} else void work(load)
</script>

<template>
  <section v-if="account?.role === 'admin'" class="console-panel" aria-labelledby="ops-title">
    <header class="panel-header study-actions ops-header"><h1 id="ops-title">运营后台</h1><button type="button" class="job-control" :disabled="busy" @click="work(load)">刷新</button></header>
    <div class="study-body study-stack" :aria-busy="busy">
      <nav class="study-actions ops-tabs" aria-label="后台功能">
        <button v-for="(label, value) in labels" :key="value" type="button" class="job-control" :aria-pressed="value === tab" :disabled="busy" @click="choose(value)">{{ label }}</button>
      </nav>
      <p v-if="error" class="account-error" role="alert">{{ error }}</p>
      <UserManagement v-if="tab === 'users'" />
      <template v-if="tab === 'dashboard' && overview">
        <ul v-if="overview.alerts.length" class="study-card study-stack" aria-label="运行告警"><li v-for="entry in overview.alerts" :key="entry">{{ alertLabels[entry] || entry }}</li></ul>
        <div class="study-card study-stack">
          <div class="study-actions"><strong>当前研究队列</strong><span>{{ overview.queued_runs }} 项</span></div>
          <div class="study-actions"><strong>近 30 天研究失败</strong><span v-for="(count, code) in overview.failures" :key="code">{{ code }}（{{ count }}）</span><span v-if="!Object.keys(overview.failures).length">0 项</span></div>
        </div>
        <div class="study-card study-stack"><h2>近 30 天事件总量</h2><div v-if="counts.length" class="ops-metrics">
          <div v-for="[event, count] in counts" :key="event"><span>{{ eventLabels[event] || event }}</span><strong>{{ count }}</strong></div>
        </div><p v-else>暂无统计记录。</p></div>
        <details v-if="overview.events.length" class="study-card"><summary>每日趋势</summary>
          <div class="ops-table"><table><thead><tr><th>日期（UTC）</th><th>操作</th><th>次数</th></tr></thead><tbody>
            <tr v-for="entry in [...overview.events].reverse()" :key="entry.day + entry.event_name + entry.event_version"><td>{{ entry.day }}</td><td>{{ eventLabels[entry.event_name] || entry.event_name }}</td><td>{{ entry.count }}</td></tr>
          </tbody></table></div>
        </details>
      </template>
      <template v-else-if="tab === 'sources'">
        <ul class="study-stack"><li v-for="item in sourceList" :key="item.id" class="study-card study-stack">
          <div class="study-actions ops-header"><strong>{{ item.name }}</strong><button type="button" class="job-control" @click="editSource(item)">{{ item.enabled ? '停用' : '启用' }}</button></div>
          <div class="study-actions"><span>{{ item.enabled ? '已启用' : '已停用' }} · {{ item.license_status }}</span><span>最近同步 {{ formatJobDate(item.last_attempt_at, true) }}</span><span>最近成功 {{ formatJobDate(item.last_success_at, true) }}</span><span>{{ item.latest_status || '暂无记录' }} {{ item.latest_error }}</span></div>
          <a v-if="httpLink(item.base_url)" class="job-link" :href="httpLink(item.base_url)" target="_blank" rel="noopener noreferrer">来源站点</a>
        </li></ul><p v-if="!sourceList.length && !busy">暂无来源记录。</p>
      </template>
      <template v-else-if="tab === 'jobs'">
        <form class="study-actions" @submit.prevent="offset = 0; work(load)"><label>检索公开岗位<input v-model="query" maxlength="200" placeholder="岗位或企业名称" /></label><button type="submit" class="job-control" :disabled="busy">搜索</button></form>
        <ul class="study-stack"><li v-for="item in jobList" :key="item.id" class="study-card study-actions ops-header">
          <div><strong>{{ item.title }}</strong><p>{{ item.company }} · {{ item.location }} · {{ item.hidden ? '已下架' : '可审核' }}</p></div>
          <button type="button" class="job-control" :disabled="busy" @click="editJob(item.id)">审核证据</button>
        </li></ul><p v-if="!jobList.length && !busy">暂无匹配岗位。</p>
      </template>
      <template v-else-if="tab === 'feedback'">
        <ul class="study-stack"><li v-for="item in feedback" :key="item.id" class="study-card study-stack">
          <div class="study-actions ops-header"><strong>{{ stateLabels[item.status] }} · {{ { job: '岗位', resource: '学习资源', recommendation: '推荐', general: '网站' }[item.target_type] }}</strong><time>{{ formatJobDate(item.created_at, true) }}</time></div>
          <p>{{ item.message }}</p><p v-if="item.resolution_note">处理说明 {{ item.resolution_note }}</p>
          <div class="study-actions"><button v-if="item.target_type === 'job' && item.target_id" type="button" class="job-link" :disabled="busy" @click="editJob(item.target_id)">核查关联岗位</button>
            <button v-if="item.status === 'open' || item.status === 'in_review'" type="button" class="job-control" @click="handleFeedback(item)">处理反馈</button></div>
        </li></ul><p v-if="!feedback.length && !busy">暂无反馈。</p>
      </template>
      <template v-else-if="tab === 'curriculum'">
        <div class="study-card study-stack"><h2>技能词典</h2><div class="study-actions">
          <label>选择技能<select v-model="selectedSkill"><option value="">请选择</option><option v-for="item in skills" :key="item.id" :value="item.id">{{ item.name }}</option></select></label>
          <button type="button" class="job-control" :disabled="!selectedSkill || busy" @click="editDictionary">编辑别名与前置知识</button>
        </div><ul v-if="skillFeedback.length" class="study-stack"><li v-for="item in skillFeedback" :key="item.id" class="study-actions">
          <span>{{ item.message }}</span><button type="button" class="job-link" @click="open('skillFeedback', '处理技能反馈', () => resolveFeedback(item.id, csrf, reason))">处理</button>
        </li></ul></div>
        <div class="study-card study-stack"><h2>学习资源</h2><ul class="study-stack"><li v-for="item in resourceList" :key="item.id" class="study-actions ops-header">
          <span><a v-if="httpLink(item.url)" class="job-link" :href="httpLink(item.url)" target="_blank" rel="noopener noreferrer">{{ item.title }}</a><template v-else>{{ item.title }}</template> · {{ item.review_status === 'approved' ? '已审核' : '停用' }}</span>
          <button type="button" class="job-control" @click="editResource(item)">维护</button>
        </li></ul></div>
      </template>
      <template v-else-if="tab === 'audit'">
        <div v-if="auditRows.length" class="ops-table"><table><thead><tr><th>时间</th><th>操作</th><th>原因</th><th>操作人</th><th>请求 ID</th></tr></thead><tbody>
          <tr v-for="item in auditRows" :key="item.id"><td>{{ formatJobDate(item.created_at, true) }}</td><td><details><summary>{{ item.action }}</summary><p>{{ item.target_type }} · {{ item.target_id }}</p><p>{{ JSON.stringify(item.before_summary) }}</p><p>{{ JSON.stringify(item.after_summary) }}</p></details></td><td>{{ item.reason }}</td><td>{{ item.actor_user_id }}</td><td>{{ item.request_id }}</td></tr>
        </tbody></table></div><p v-else-if="!busy">暂无审计日志。</p>
      </template>
      <div v-if="offset || more" class="study-actions">
        <button type="button" class="job-control" :disabled="!offset || busy" @click="offset -= 40; work(load)">上一页</button>
        <button type="button" class="job-control" :disabled="!more || busy" @click="offset += 40; work(load)">下一页</button>
      </div>
    </div>
    <dialog ref="editor" class="ops-dialog console-panel" aria-labelledby="ops-editor">
      <header class="panel-header study-actions ops-header"><h2 id="ops-editor">{{ heading }}</h2><CloseButton @click="editor?.close()" /></header>
      <form class="study-body study-stack" @submit.prevent="confirmEdit">
        <template v-if="mode === 'job' && job">
          <div class="study-actions"><a v-if="httpLink(job.source_url)" class="job-link" :href="httpLink(job.source_url)" target="_blank" rel="noopener noreferrer">官方来源</a><span>最近核验 {{ formatJobDate(job.last_verified_at, true) }}</span></div>
          <details class="study-card"><summary>当前版本字段证据</summary><ul class="study-stack"><li v-for="entry in job.evidence" :key="entry.id">
            <label>{{ entry.field_name }} · {{ entry.source_excerpt }}<select v-model="evidenceReviews[entry.id]"><option :value="undefined">现有状态 {{ { pending: '待审核', approved: '通过', rejected: '驳回' }[entry.review_status] || entry.review_status }}</option><option value="approved">通过</option><option value="rejected">驳回</option></select></label>
          </li></ul></details>
          <label>岗位名称<input v-model="title" maxlength="200" required /></label><label>工作地点<input v-model="location" maxlength="200" /></label>
          <label class="study-check"><input v-model="hidden" type="checkbox" />下架此岗位及其历史</label>
        </template>
        <label v-if="mode === 'source'" class="study-check"><input v-model="sourceEnabled" type="checkbox" />启用该招聘源并允许公开显示</label>
        <label v-if="mode === 'feedback'">处理状态<select v-model="status"><option value="in_review">处理中</option><option value="resolved">已解决</option><option value="rejected">已关闭</option></select></label>
        <template v-if="mode === 'resource'"><label>资源名称<input v-model="title" maxlength="200" required /></label><label>资源链接<input v-model="url" type="url" required /></label>
          <label>资源状态<select v-model="resourceState"><option value="approved">已审核</option><option value="disabled">停用</option></select></label></template>
        <template v-if="mode === 'skill'"><label>技能别名（逗号分隔）<input v-model="aliases" /></label><label>前置知识<select v-model="prerequisites" multiple size="5"><option v-for="item in skills.filter(entry => entry.id !== selectedSkill)" :key="item.id" :value="item.id">{{ item.name }}</option></select></label></template>
        <label>处理原因<textarea v-model="reason" rows="3" required minlength="2" maxlength="1500" /></label>
        <p v-if="editError" class="account-error" role="alert">{{ editError }}</p>
        <button type="submit" class="job-control primary-control" :disabled="busy || reason.trim().length < 2">保存处理结果</button>
      </form>
    </dialog>
  </section>
  <section v-else class="console-panel"><header class="panel-header"><h1>需要管理员权限</h1></header><div class="study-body"><RouterLink class="job-link" to="/jobs">返回岗位广场</RouterLink></div></section>
</template>
