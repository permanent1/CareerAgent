<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { getApplication, getNotifications, listApplications, markNotification, noticeLabels, savedJobs, setSaved, stageLabels, type Application, type Inbox, type Stage } from '../api/jobActions'
import ApplicationsEditor from '../components/ApplicationsEditor.vue'
import JobSubscriptions from '../components/JobSubscriptions.vue'
import ApplicationCard from '../components/ApplicationCard.vue'
import { formatJobDate, httpLink } from '../components/jobPresentation'
import { account } from '../stores/session'

const token = computed(() => account.value?.csrf_token || '')
const route = useRoute()
const router = useRouter()
const tab = ref<'applications' | 'saved' | 'subscriptions' | 'notifications'>('applications')
const view = ref<'board' | 'table'>('board')
const archived = ref(false)
const page = ref(0)
const rows = ref<Application[]>([])
const bookmarks = ref<Awaited<ReturnType<typeof savedJobs>>['items']>([])
const inbox = ref<Inbox>()
const unreadOnly = ref(false)
const pending = ref(false)
const loading = ref(false)
const error = ref('')
const edit = ref<{ item?: Application; jobId?: string }>()
const columns: { title: string; stages: Stage[] }[] = [
  { title: '准备投递', stages: ['preparing'] }, { title: '已投递', stages: ['submitted'] },
  { title: '笔试', stages: ['assessment'] }, { title: '面试', stages: ['interview'] },
  { title: 'Offer / 结束', stages: ['offer', 'rejected', 'withdrawn', 'closed'] },
]
const unreadCount = ref<number | null>(null)
function updated(item: Application) {
  rows.value = item.is_archived !== archived.value
    ? rows.value.filter(row => row.id !== item.id)
    : rows.value.map(row => row.id === item.id ? item : row)
}
const uid = /^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i
const tabs = { applications: '投递记录', saved: '收藏岗位', subscriptions: '岗位订阅', notifications: '站内通知' } as const
let reloadVersion = 0

async function work(task: () => Promise<void>) {
  if (pending.value) return
  pending.value = true
  error.value = ''
  try { await task() }
  catch (cause) { error.value = cause instanceof Error ? cause.message : '请求失败，请重试。' }
  finally { pending.value = false }
}

async function reload() {
  const version = ++reloadVersion
  loading.value = true
  error.value = ''
  try {
    if (tab.value === 'applications') {
      const data = await listApplications(archived.value, page.value * 40, 40)
      if (version === reloadVersion) rows.value = data.items
    } else if (tab.value === 'saved') {
      const data = await savedJobs()
      if (version === reloadVersion) bookmarks.value = data.items
    } else if (tab.value === 'notifications') {
      const data = await getNotifications(unreadOnly.value, page.value * 40)
      if (version === reloadVersion) inbox.value = data
    }
  } catch (cause) {
    if (version === reloadVersion) error.value = cause instanceof Error ? cause.message : '请求失败，请重试。'
  } finally {
    if (version === reloadVersion) loading.value = false
  }
}

async function open(item: string) { await work(async () => { edit.value = { item: await getApplication(item) } }) }
function close() {
  edit.value = undefined
  if (route.query.job || route.query.record) void router.replace({ query: { tab: tab.value } })
}
async function saved() { close(); await reload() }
function title(row: Application) { return row.job?.title || row.manual_job_title || '关联岗位当前不可见' }
function company(row: Application) { return row.job?.company || row.manual_company_name || '—' }
function choose(value: typeof tab.value) { void router.replace({ query: value === 'applications' ? {} : { tab: value } }) }

watch(() => route.query.tab, value => {
  page.value = 0
  tab.value = typeof value === 'string' && Object.hasOwn(tabs, value) ? value as typeof tab.value : 'applications'
  void reload()
}, { immediate: true })
onMounted(() => {
  void getNotifications(true).then(value => { unreadCount.value = value.unread_count }).catch(() => {})
  const { job, record } = route.query
  if (typeof job === 'string' && uid.test(job)) edit.value = { jobId: job }
  if (typeof record === 'string' && uid.test(record)) {
    // Load the linked record independently of the first page of applications.
    void getApplication(record).then(item => { edit.value = { item } }).catch(cause => { error.value = cause.message })
  }
})
</script>

<template>
  <section class="console-panel applications" aria-labelledby="applications-heading">
    <header class="panel-header study-actions applications-header"><div><p class="eyebrow">APPLICATION TRACKER</p><h1 id="applications-heading">我的投递</h1><p class="page-description">每一次尝试都有迹可循，管理进度，准备下一步。</p></div>
      <button type="button" class="job-control primary-control" @click="edit = {}">新增投递</button></header>
    <div class="study-body study-stack" :aria-busy="loading || pending">
      <nav class="study-actions action-tabs" aria-label="投递工作区"><button v-for="(label, key) in tabs" :key="key" type="button" class="job-control" :disabled="pending" :aria-pressed="tab === key" @click="choose(key)">{{ label }}</button></nav>
      <p v-if="error" class="account-error" role="alert">{{ error }} <button class="job-link" type="button" @click="reload">重试</button></p>
      <template v-if="tab === 'applications'">
        <div class="study-actions action-tabs"><button type="button" class="job-control" :aria-pressed="view === 'board'" @click="view = 'board'">看板</button>
          <button type="button" class="job-control" :aria-pressed="view === 'table'" @click="view = 'table'">表格</button>
          <label class="study-check"><input v-model="archived" type="checkbox" @change="page = 0; reload()" />查看已归档</label></div>
        <div class="application-metrics" aria-label="投递概览">
          <div v-for="column in columns" :key="column.title"><span>{{ column.title }}</span><strong>{{ rows.filter(row => column.stages.includes(row.stage)).length }}</strong></div>
        </div>
        <p class="metrics-caption">阶段统计基于当前页 {{ rows.length }} 条记录<span v-if="unreadCount != null"> · {{ unreadCount }} 条未读提醒</span></p>
        <p v-if="!rows.length && !loading">暂无投递记录。你可以关联站内岗位，或手动记录站外投递。</p>
        <div v-if="view === 'board'" class="board-scroll" tabindex="0" role="region" aria-label="投递看板"><div class="board">
          <section v-for="column in columns" :key="column.title" class="board-column"><h2>{{ column.title }} <small>{{ rows.filter(row => column.stages.includes(row.stage)).length }}</small></h2>
            <div class="column-body">
              <ApplicationCard v-for="row in rows.filter(item => column.stages.includes(item.stage))" :key="row.id"
                :item="row" :csrf="token" @updated="updated" @open="open" />
              <p v-if="!rows.some(row => column.stages.includes(row.stage))" class="empty-column">暂无记录</p>
            </div>
          </section>
        </div></div>
        <div v-else class="table-scroll"><table aria-label="投递表格"><thead><tr><th>岗位</th><th>企业</th><th>阶段</th><th>投递日期</th><th>跟进时间</th><th>操作</th></tr></thead>
          <tbody><tr v-for="row in rows" :key="row.id"><td>{{ title(row) }}</td><td>{{ company(row) }}</td><td>{{ stageLabels[row.stage] }}</td><td>{{ row.applied_on || '—' }}</td><td>{{ formatJobDate(row.next_action_at, true) }}</td><td><button type="button" class="job-link" @click="open(row.id)">编辑</button></td></tr></tbody></table></div>
        <div v-if="page || rows.length === 40" class="study-actions"><button type="button" class="job-control" :disabled="!page || loading" @click="page--; reload()">上一页</button><span>第 {{ page + 1 }} 页</span><button type="button" class="job-control" :disabled="rows.length < 40 || loading" @click="page++; reload()">下一页</button></div>
        <section class="subscription-panel"><h2>岗位变更订阅</h2><JobSubscriptions :csrf="token" /></section>
      </template>
      <template v-else-if="tab === 'saved'">
        <RouterLink v-if="bookmarks.length" class="job-link" :to="{ path: '/learn', query: { saved: '1' } }">从收藏制定学习计划</RouterLink>
        <ul v-if="bookmarks.length" class="study-stack" aria-label="收藏清单"><li v-for="row in bookmarks" :key="row.job_id" class="study-card bookmark">
          <div><RouterLink class="job-link" :to="{ path: '/jobs', query: { job: row.job_id } }">{{ row.job.title }}</RouterLink><p>{{ row.job.company }} · {{ row.job.location }}</p></div>
          <button type="button" class="job-control" :disabled="pending" @click="work(async () => { await setSaved(row.job_id, false, token); await reload() })">取消收藏</button>
        </li></ul>
        <p v-else-if="!loading">暂无收藏岗位。</p>
      </template>
      <JobSubscriptions v-else-if="tab === 'subscriptions'" :csrf="token" />
      <template v-else>
        <div class="study-actions"><strong>未读 {{ inbox?.unread_count || 0 }} 条</strong><label class="study-check"><input v-model="unreadOnly" type="checkbox" @change="page = 0; reload()" />只看未读</label><button type="button" class="job-control" @click="reload">刷新通知</button></div>
        <ul v-if="inbox?.items.length" class="study-stack" aria-label="通知列表"><li v-for="item in inbox.items" :key="item.id" class="study-card study-stack">
          <div class="study-actions"><strong>{{ item.company }} · {{ item.title }}</strong><span>{{ noticeLabels[item.change_type] || '岗位变更' }}</span><time :datetime="item.detected_at">{{ formatJobDate(item.detected_at, true) }}</time></div>
          <p v-if="item.changed_fields.length">更新字段 {{ item.changed_fields.map(field => ({ requirements: '任职要求', responsibilities: '岗位职责', skills: '技术栈', verification_status: '核验状态', description: 'JD 正文' }[field] || field)).join('、') }}</p>
          <div class="study-actions"><RouterLink class="job-link" :to="{ path: '/jobs', query: { job: item.job_id, snapshot: item.snapshot_id } }">查看岗位快照</RouterLink>
            <a v-if="httpLink(item.source_url)" class="job-link" :href="httpLink(item.source_url)" target="_blank" rel="noopener noreferrer">来源网页</a>
            <button type="button" class="job-control" :disabled="pending" @click="work(async () => { await markNotification(item.id, !item.read_at, token); await reload() })">{{ item.read_at ? '标为未读' : '标为已读' }}</button></div>
        </li></ul><p v-else-if="!loading">暂无站内通知。</p>
        <div v-if="page || inbox?.items.length === 40" class="study-actions"><button type="button" class="job-control" :disabled="!page || loading" @click="page--; reload()">上一页</button><span>第 {{ page + 1 }} 页</span><button type="button" class="job-control" :disabled="inbox?.items.length !== 40 || loading" @click="page++; reload()">下一页</button></div>
      </template>
    </div>
    <ApplicationsEditor v-if="edit" :key="edit.item?.id || edit.jobId || 'new'" :item="edit.item" :job-id="edit.jobId" :csrf="token" @saved="saved" @close="close" />
  </section>
</template>

<style scoped>
.applications { min-width: 0; }
.applications-header, .bookmark { justify-content: space-between; }
.bookmark { display: flex; gap: 9px; align-items: center; }
.action-tabs [aria-pressed='true'] { border-color: var(--brand); color: var(--brand); }
.board-scroll, .table-scroll { min-width: 0; overflow-x: auto; }
.board { display: grid; grid-template-columns: repeat(5, minmax(205px, 1fr)); gap: 12px; min-width: 1080px; }
.board-column { min-height: 300px; background: var(--subtle); border: 1px solid var(--border); border-radius: 5px; }
.board-column h2 { display: flex; align-items: center; justify-content: space-between; padding: 12px; border-bottom: 1px solid var(--border); font-size: 13px; font-weight: 650; }
.board-column h2 small { padding: 1px 6px; border: 1px solid var(--border); border-radius: 3px; background: var(--surface); }
.column-body { display: grid; gap: 10px; padding: 10px; }
.empty-column { text-align: center; padding: 24px 0; font-size: 12px; color: var(--secondary); }
.application-metrics { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); border: 1px solid var(--border); border-radius: 5px; }
.application-metrics > div { display: grid; gap: 5px; padding: 14px; border-inline-end: 1px solid var(--border); }
.application-metrics > div:last-child { border: 0; }
.application-metrics span { font-size: 12px; color: var(--secondary); }
.application-metrics strong { font-size: 19px; }
.subscription-panel { display: grid; gap: 14px; padding-top: 10px; border-top: 1px solid var(--border); }
.subscription-panel h2 { font-weight: 650; }
.board-column small, time { color: var(--secondary); }
table { min-width: 560px; width: 100%; border-collapse: collapse; }
th, td { padding: 8px; text-align: start; border-bottom: 1px solid var(--border); }
th { background: var(--subtle); }
.applications-header { padding: 12px 18px; background: white; }
.applications-header h1 { font-size: 21px; margin-block: 5px 7px; }
.application-metrics { grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 10px; border: 0; }
.application-metrics > div { padding: 14px; border: 1px solid var(--border) !important; border-radius: 15px; background: white; box-shadow: 0 2px 4px #172b4d03; }
.application-metrics strong { font-size: 23px; color: #17283f; margin-top: 6px; }
.board-column { border-radius: 14px; background: #f6f8fb; }
.board-column h2 { padding: 12px; }
.metrics-caption { color: #8692a5; font-size: 11px; }
.applications :deep(.application-card) { border-radius: 12px; padding: 12px; box-shadow: 0 2px 4px #172b4d04; }
.applications :deep(.application-card textarea), .applications :deep(.application-card select) { border-radius: 8px; }
.action-tabs { margin-block: 5px; }
@media (max-width: 700px) { .application-metrics { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
</style>
