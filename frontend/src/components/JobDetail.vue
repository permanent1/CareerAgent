<script setup lang="ts">
import RecommendationPanel from './RecommendationPanel.vue'
import { trackOfficialClick } from '../api/operations'
import FeedbackDialog from './FeedbackDialog.vue'
import { Bookmark, Copy, ExternalLink, GitBranch, History, Sparkles } from 'lucide-vue-next'
import { computed, nextTick, onUnmounted, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { getJobHistory, getJobSnapshot, type JobDetail, type JobHistory, type JobSnapshot } from '../api/jobs'
import JobMatchPanel from './JobMatchPanel.vue'
import JobActions from './JobActions.vue'
import { categoryLabels, formatJobDate, httpLink, isCollectedSummary, jobPreview, qualifications, sourceLabels, statusLabels } from './jobPresentation'

const props = defineProps<{ job: JobDetail; csrf?: string; initialSnapshotId?: string; bookmarkPending?: boolean }>()
defineEmits<{ toggleBookmark: [] }>()
type DetailTab = 'match' | 'snapshot'
const tabs = [{ id: 'match', label: '匹配解释' }, { id: 'snapshot', label: 'JD 原文与快照' }] as const
const tab = ref<DetailTab>('match')
const matchVisited = ref(!props.initialSnapshotId)
const tabList = ref<HTMLElement>()
const jdPanel = ref<HTMLElement>()
const copyStatus = ref('')
const history = ref<JobHistory>()
const snapshot = ref<JobSnapshot>()
const snapshotId = ref('')
const loadingHistory = ref(false)
const loadingSnapshot = ref(false)
const historyError = ref(false)
const snapshotError = ref(false)
const historyPanel = ref<HTMLDetailsElement>()
const snapshotPanel = ref<HTMLElement>()
let historyRequest: AbortController | undefined
let snapshotRequest: AbortController | undefined

const status = computed(() => statusLabels[props.job.verification_status])
const source = computed(() => httpLink(props.job.source_url))
const sourceHost = computed(() => source.value ? new URL(source.value).hostname : '')
const sourceLabel = computed(() => sourceLabels[props.job.source_kind])
const snapshotSource = computed(() => httpLink(snapshot.value?.source_url))
const learnRoute = computed(() => ({ path: '/learn', query: { job: props.job.id, snapshot: props.initialSnapshotId ?? props.job.current_snapshot_id } }))
const excerptLabel = computed(() => snapshotLabel(props.job.description))
const deadlinePassed = computed(() => !!props.job.deadline_at && Date.parse(props.job.deadline_at) < Date.now())
const application = computed(() => props.job.visibility === 'public' && props.job.verification_status === 'open_confirmed'
  && !deadlinePassed.value ? httpLink(props.job.recruitment_url) : undefined)
const pay = computed(() => {
  const { salary_min: min, salary_max: max, salary_currency: currency, salary_period: period } = props.job
  if (min == null && max == null) return ''
  const amount = min != null && max != null ? `${min}–${max}` : min != null ? `${min} 起` : `最高 ${max}`
  const periods: Record<string, string> = { hour: '小时', day: '天', week: '周', month: '月', year: '年' }
  return [amount, currency, period && `/ ${periods[period] ?? period}`].filter(Boolean).join(' ')
})

const fieldLabels: Record<string, string> = {
  title: '岗位名称', company_name: '企业', location_text: '地点', job_category: '岗位方向',
  employment_type: '招聘类别', degree_requirement: '学历', graduation_year: '毕业届别',
  min_experience_months: '工作经验', requirements: '任职要求', responsibilities: '岗位职责',
  skills: '技术标签', description: 'JD 原文', source_url: '来源链接', deadline_at: '截止时间',
  salary_min: '最低薪资', salary_max: '最高薪资', salary_currency: '薪资币种', salary_period: '计薪周期',
  posted_at: '发布时间', verification_status: '核验状态',
}
const changeLabels: Record<string, string> = {
  new: '首次发现', updated: '岗位更新', content_changed: '岗位内容更新',
  removed_suspected: '疑似下架', closed_confirmed: '确认关闭', reopened: '重新开放',
}

function describeDiff(value: unknown): string {
  if (value == null || value === '') return '未记录'
  if (Array.isArray(value)) return value.length ? value.map(describeDiff).join('、') : '未记录'
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

function snapshotLabel(description: string) {
  if (isCollectedSummary(description)) return '官网岗位摘要快照'
  if (props.job.source_kind === 'source_page') return 'JD 原文快照'
  return '岗位收录文本快照'
}

async function copySource() {
  if (!source.value) return
  try {
    await navigator.clipboard.writeText(source.value)
    copyStatus.value = '已复制来源链接'
  } catch {
    copyStatus.value = '复制失败，请从来源链接复制地址。'
  }
}

function moveTab(event: KeyboardEvent) {
  if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return
  event.preventDefault()
  tab.value = event.key === 'Home' ? 'match'
    : event.key === 'End' ? 'snapshot' : tab.value === 'match' ? 'snapshot' : 'match'
  tabList.value?.querySelector<HTMLElement>(`#job-tab-${tab.value}`)?.focus()
}

async function openJd(showHistory = false) {
  tab.value = 'snapshot'
  if (!showHistory) {
    snapshotRequest?.abort()
    loadingSnapshot.value = false
    snapshotError.value = false
    snapshotId.value = ''
    snapshot.value = undefined
  }
  await nextTick()
  const target = showHistory ? historyPanel.value?.querySelector('summary') : jdPanel.value
  if (showHistory && historyPanel.value) {
    historyPanel.value.open = true
    void loadHistory()
  }
  target?.focus({ preventScroll: true })
  target?.scrollIntoView({ block: 'nearest' })
}

async function loadHistory() {
  if (loadingHistory.value || history.value) return
  const controller = new AbortController()
  historyRequest = controller
  historyError.value = false
  loadingHistory.value = true
  try {
    history.value = await getJobHistory(props.job.id, props.csrf, controller.signal)
  } catch {
    if (!controller.signal.aborted) historyError.value = true
  } finally {
    loadingHistory.value = false
  }
}

async function loadSnapshot(id: string) {
  snapshotRequest?.abort()
  const controller = new AbortController()
  snapshotRequest = controller
  snapshotId.value = id
  snapshot.value = undefined
  snapshotError.value = false
  loadingSnapshot.value = true
  try {
    const result = await getJobSnapshot(props.job.id, id, props.csrf, controller.signal)
    if (!controller.signal.aborted) snapshot.value = result
  } catch {
    if (!controller.signal.aborted) snapshotError.value = true
  } finally {
    if (!controller.signal.aborted) loadingSnapshot.value = false
  }
}

function onHistoryToggle(event: Event) {
  if ((event.currentTarget as HTMLDetailsElement).open && !historyError.value) void loadHistory()
}

watch(tab, current => { if (current === 'match') matchVisited.value = true })

watch(() => props.initialSnapshotId, async id => {
  if (!id) return
  tab.value = 'snapshot'
  await nextTick()
  if (historyPanel.value) historyPanel.value.open = true
  void loadHistory()
  await loadSnapshot(id)
  if (props.initialSnapshotId === id && snapshot.value?.id === id) {
    await nextTick()
    snapshotPanel.value?.scrollIntoView({ block: 'start' })
  }
}, { immediate: true })

onUnmounted(() => {
  historyRequest?.abort()
  snapshotRequest?.abort()
})
</script>

<template>
  <article class="job-detail">
    <div class="detail-body">
      <div class="detail-heading">
        <div class="detail-identity">
          <div class="title-line">
            <h2>{{ job.title }}</h2>
            <span class="job-status" :data-status="job.verification_status">{{ status }}</span>
          </div>
          <p class="job-company">{{ [job.company_name, job.location_text, qualifications(job)].filter(Boolean).join(' · ') || '企业与地点未披露' }}</p>
        </div>
        <div v-if="csrf" class="source-actions detail-actions">
          <button type="button" class="job-control bookmark-detail" :aria-pressed="!!job.saved" :disabled="bookmarkPending" @click="$emit('toggleBookmark')">
            <Bookmark :size="14" :fill="job.saved ? 'currentColor' : 'none'" aria-hidden="true" /> {{ job.saved ? '已收藏' : '收藏岗位' }}
          </button>
          <RouterLink class="job-control" :to="learnRoute"><GitBranch :size="14" aria-hidden="true" /> 查看岗位知识</RouterLink>
          <RouterLink class="job-control" :to="{ path: '/research', query: { job: job.id } }"><Sparkles :size="14" aria-hidden="true" /> AI 深度研究</RouterLink>
        </div>
      </div>
      <RecommendationPanel :value="job.recommendation" />
      <div class="source-block">
        <div class="source-actions">
          <h3>岗位来源</h3>
          <a v-if="source" :href="source" target="_blank" rel="noopener noreferrer" class="job-link">
            {{ sourceLabel }} · {{ sourceHost }} <ExternalLink :size="13" aria-hidden="true" />
          </a>
          <span v-else>{{ sourceLabel }}</span>
          <span class="source-name">{{ job.source_name }}</span>
          <a v-if="application" :href="application" target="_blank" rel="noopener noreferrer" class="job-link" @click="trackOfficialClick(job.id)">
            官方投递 <ExternalLink :size="13" aria-hidden="true" />
          </a>
        </div>
        <div class="source-foot">
          <dl class="dates-grid">
            <div><dt>发布</dt><dd>{{ formatJobDate(job.posted_at, true) }}</dd></div>
            <div><dt>首次发现</dt><dd>{{ formatJobDate(job.first_seen_at, true) }}</dd></div>
            <div><dt>最近核验</dt><dd>{{ formatJobDate(job.last_verified_at, true) }}</dd></div>
            <div v-if="job.last_verified_at"><dt>核验周期</dt><dd>14 天</dd></div>
            <div v-if="job.deadline_at"><dt>截止时间</dt><dd>{{ formatJobDate(job.deadline_at, true) }}</dd></div>
          </dl>
          <div class="source-actions source-tools">
            <button v-if="source" type="button" class="job-link" @click="copySource"><Copy :size="13" aria-hidden="true" /> 复制链接</button>
            <button type="button" class="job-link" @click="openJd(true)">版本历史{{ history?.versions.length ? ` (${history.versions.length})` : '' }}</button>
            <FeedbackDialog v-if="csrf && job.visibility === 'public'" target="job" :id="job.id" label="纠错反馈" />
          </div>
        </div>
        <p v-if="copyStatus" role="status" class="source-name">{{ copyStatus }}</p>
        <p v-if="deadlinePassed || job.verification_status !== 'open_confirmed'" class="verification-note">
          <template v-if="deadlinePassed">已超过来源记录的截止时间。请在投递前核对原始来源。</template>
          <template v-else-if="job.verification_status === 'closed_confirmed'">来源已确认关闭此岗位。</template>
          <template v-else-if="job.verification_status === 'suspected_removed'">来源暂时找不到此岗位。请在投递前核对原始来源。</template>
          <template v-else-if="job.verification_status === 'stale'">最近核验已超时。请在投递前核对原始来源。</template>
          <template v-else>尚无可靠的开放状态核验。请在投递前核对原始来源。</template>
        </p>
      </div>
      <div class="description-heading">
        <h3>岗位描述</h3>
        <span>{{ job.job_category ? categoryLabels[job.job_category] ?? job.job_category : '' }}</span>
        <button class="job-link" type="button" @click="openJd()">查看完整 JD</button>
      </div>
      <div v-if="job.responsibilities.length || job.requirements.length" class="jd-excerpts">
        <div v-if="job.responsibilities.length">
          <h3>岗位职责</h3>
          <ul><li v-for="(item, index) in job.responsibilities" :key="index">{{ item }}</li></ul>
        </div>
        <div v-if="job.requirements.length">
          <h3>任职要求</h3>
          <ul><li v-for="(item, index) in job.requirements" :key="index">{{ item }}</li></ul>
        </div>
      </div>
      <p v-else class="overview-summary">{{ jobPreview(job.description_summary) || '暂未提取岗位职责与任职要求。' }}</p>
      <ul v-if="job.skills.length" class="job-skills detail-skills" aria-label="从岗位资料提取的技术标签">
        <li v-for="skill in job.skills" :key="skill">{{ skill }}</li>
      </ul>
      <div v-if="csrf" class="research-shortcut">
        <JobActions :job-id="job.id" hide-bookmark />
        <RouterLink class="job-link" :to="{ path: '/research', query: { job: job.id, mode: 'quick' } }">解读这条 JD</RouterLink>
      </div>
    </div>
    <div ref="tabList" class="detail-tabs" role="tablist" aria-label="岗位详情内容" @keydown="moveTab">
      <button v-for="item in tabs" :id="`job-tab-${item.id}`" :key="item.id" type="button" role="tab"
        :aria-selected="tab === item.id" :aria-controls="`job-panel-${item.id}`"
        :tabindex="tab === item.id ? 0 : -1" @click="tab = item.id">{{ item.label }}</button>
    </div>
    <section v-show="tab === 'match'" id="job-panel-match" class="detail-body" role="tabpanel" aria-labelledby="job-tab-match" tabindex="0">
      <JobMatchPanel v-if="tab === 'match' || matchVisited" :key="`${job.current_snapshot_id}:${csrf || ''}`"
        :job-id="job.id" :snapshot-id="job.current_snapshot_id" :csrf="csrf" />
    </section>
    <section v-show="tab === 'snapshot'" id="job-panel-snapshot" ref="jdPanel" class="detail-body" role="tabpanel" aria-labelledby="job-tab-snapshot" tabindex="0">
      <div class="snapshot-header">
        <h3>{{ excerptLabel }} · 当前版本</h3>
        <span>薪资 {{ pay || '未披露' }}</span>
      </div>
      <p class="jd-text snapshot">{{ job.description || '暂无可查看的岗位正文。' }}</p>
      <p v-if="excerptLabel === '官网岗位摘要快照' && source" class="snapshot-note">详细职责与任职要求可在<a :href="source" target="_blank" rel="noopener noreferrer" class="job-link">招聘来源页查看 <ExternalLink :size="13" aria-hidden="true" /></a>。</p>
      <details v-if="job.evidence.length" class="detail-disclosure">
        <summary>字段证据</summary>
        <dl class="evidence-list">
          <div v-for="(item, index) in job.evidence" :key="index">
            <dt>{{ fieldLabels[item.field_name] ?? item.field_name }}<small v-if="item.extraction_method === 'admin_reviewed'"> · 后台更正</small></dt>
            <dd><blockquote>{{ item.source_excerpt }}</blockquote></dd>
          </div>
        </dl>
      </details>
      <details ref="historyPanel" class="detail-disclosure history-card" @toggle="onHistoryToggle">
        <summary><History :size="15" aria-hidden="true" /> 版本与变更</summary>
        <p v-if="loadingHistory" role="status">正在加载版本记录…</p>
        <div v-else-if="historyError" role="alert">
          <p>版本记录加载失败。</p>
          <button type="button" class="job-link" @click="loadHistory">重试加载记录</button>
        </div>
        <template v-else-if="history">
          <p v-if="!history.versions.length && !history.changes.length">暂无历史记录。</p>
          <ul v-if="history.versions.length" class="version-list" aria-label="岗位快照">
            <li v-for="item in history.versions" :key="item.id">
              <button type="button" class="job-link" :aria-pressed="snapshotId === item.id" @click="loadSnapshot(item.id)">
                第 {{ item.version }} 版 · {{ formatJobDate(item.fetched_at, true) }}
                <span v-if="item.id === job.current_snapshot_id">（当前）</span>
              </button>
            </li>
          </ul>
        </template>
          <p v-if="loadingSnapshot" role="status">正在加载快照…</p>
          <div v-else-if="snapshotError" role="alert">
            <p>快照加载失败。</p>
            <button type="button" class="job-link" @click="loadSnapshot(snapshotId)">重试加载快照</button>
          </div>
          <section v-else-if="snapshot" ref="snapshotPanel" class="snapshot" :aria-label="`第 ${snapshot.version} 版快照`">
            <h3>第 {{ snapshot.version }} 版快照</h3>
            <a v-if="snapshotSource" :href="snapshotSource" target="_blank" rel="noopener noreferrer" class="job-link">
              快照来源 <ExternalLink :size="13" aria-hidden="true" />
            </a>
            <span class="snapshot-note">{{ snapshotLabel(snapshot.description) }} · {{ formatJobDate(snapshot.fetched_at, true) }}</span>
            <p class="jd-text">{{ snapshot.description || '暂无可查看的岗位正文。' }}</p>
          </section>
          <ol v-if="history?.changes.length" class="change-list" aria-label="岗位变更">
            <li v-for="(change, index) in history.changes" :key="index">
              <h3>{{ changeLabels[change.change_type] ?? '岗位变更' }} · {{ formatJobDate(change.detected_at, true) }}</h3>
              <div v-for="(diff, field) in change.diff_summary" :key="field" class="change-field">
                <h4>{{ fieldLabels[field] ?? field }}</h4>
                <dl>
                  <div><dt>变更前</dt><dd>{{ describeDiff(diff.before) }}</dd></div>
                  <div><dt>变更后</dt><dd>{{ describeDiff(diff.after) }}</dd></div>
                </dl>
              </div>
            </li>
          </ol>
      </details>
    </section>
  </article>
</template>

<style scoped>
.research-shortcut { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; margin-top: 14px; }
.job-detail { background: var(--surface); border: 1px solid var(--border); border-radius: 6px; overflow-wrap: anywhere; }
.detail-body { padding: clamp(14px, 1.35vw, 25px); scroll-margin-top: 66px; }
.detail-heading, .source-foot, .description-heading, .snapshot-header { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; }
.detail-heading { align-items: flex-start; }
.detail-heading h2 { font-size: 16px; font-weight: 700; }
.title-line, .source-actions, summary { display: flex; align-items: center; gap: 8px; }
.title-line, .source-actions { flex-wrap: wrap; }
.job-company { color: var(--secondary); margin-top: 4px; }
.detail-actions .job-control svg { color: var(--brand); }
.detail-actions .job-control:last-child svg { color: #704bfa; }
.bookmark-detail[aria-pressed='true'] { color: var(--brand); }
.source-block { margin-top: 16px; padding: 12px; background: var(--subtle); border: 1px solid var(--border); border-radius: 4px; }
.source-foot { margin-top: 8px; }
.source-actions { column-gap: 12px; }
.source-name, .snapshot-note, .snapshot-header span { color: var(--secondary); font-size: 12px; }
.detail-body h3, .detail-body h4 { font-size: 13px; font-weight: 650; }
.dates-grid { display: flex; flex-wrap: wrap; gap: 4px 12px; font-size: 12px; }
.dates-grid > div { display: flex; flex-wrap: wrap; gap: 4px; }
.dates-grid dt, .evidence-list dt, .change-field dt { color: var(--secondary); }
.verification-note { margin-top: 10px; color: #754c02; font-size: 12px; }
.description-heading { justify-content: flex-start; margin-top: 18px; }
.description-heading h3 { font-size: 15px; }
.description-heading span, .overview-summary { color: var(--secondary); }
.description-heading button { margin-inline-start: auto; }
.jd-excerpts { display: grid; gap: 12px 24px; margin-top: 10px; color: var(--secondary); }
.jd-excerpts h3 { color: var(--ink); }
.jd-excerpts ul { list-style: disc; margin: 4px 0 0; padding-inline-start: 18px; }
.jd-excerpts li + li { margin-top: 3px; }
.overview-summary, .detail-skills { margin-top: 8px; }
.detail-tabs { display: flex; flex-wrap: wrap; gap: 20px; padding-inline: clamp(14px, 1.35vw, 25px); background: var(--subtle); border-block: 1px solid var(--border); }
.detail-tabs button { padding: 10px 0 8px; border-bottom: 2px solid transparent; color: var(--secondary); }
.detail-tabs [aria-selected='true'] { color: var(--brand); border-color: var(--brand); font-weight: 650; }
.detail-disclosure { margin-top: 13px; padding-top: 10px; border-top: 1px solid var(--border); }
summary { cursor: pointer; width: fit-content; font-size: 13px; font-weight: 600; }
summary::-webkit-details-marker { display: none; }
summary::before { content: ''; height: 6px; width: 6px; margin-inline: 2px 3px; border: solid var(--secondary); border-width: 0 1px 1px 0; transform: rotate(-45deg); }
details[open] > summary::before { transform: rotate(45deg); }
.jd-text { white-space: pre-wrap; margin-top: 10px; }
.snapshot-note { margin-top: 8px; }
.evidence-list, .version-list, .change-list { display: grid; gap: 8px; margin-top: 10px; }
.evidence-list dt { font-size: 12px; }
.evidence-list blockquote { border-inline-start: 2px solid var(--border); padding-inline-start: 10px; }
.history-card > p, .history-card > div, .snapshot { margin-top: 10px; }
.snapshot, .change-list > li { background: var(--subtle); padding: 14px; border-radius: 4px; border: 1px solid var(--border); scroll-margin-top: 70px; }
.snapshot > .job-link { margin-inline-end: 8px; }
.change-field { margin-top: 8px; }
.change-field dl { display: grid; gap: 5px; font-size: 12px; }
.change-field dd { white-space: pre-wrap; }
@media (min-width: 700px) {
  .jd-excerpts { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
</style>
