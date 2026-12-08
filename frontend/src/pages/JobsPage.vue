<script setup lang="ts">
import CloseButton from '../components/CloseButton.vue'
import FeedbackDialog from '../components/FeedbackDialog.vue'
import ChinaCareersDirectory from '../components/ChinaCareersDirectory.vue'
import { Bookmark, ChevronLeft, ChevronRight, FilePlus2, Search, X } from 'lucide-vue-next'
import { computed, nextTick, onUnmounted, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { ApiError } from '../api/client'
import { setSaved } from '../api/jobActions'
import { verifyJobs } from '../api/operations'
import {
  deleteSavedSearch, getJob, getJobs, getSavedSearches, importJob, saveSearch,
  type JobDetail as JobDetailData, type JobSearch, type JobSort, type JobSummary,
  type JobView, type JobsResult, type SavedSearch,
} from '../api/jobs'
import JobDetail from '../components/JobDetail.vue'
import { categoryLabels, degreeLabels, formatJobDate, httpLink, jobPreview, qualifications, recruitmentCategories, statusLabels } from '../components/jobPresentation'
import { availableEmployers, jobCities } from '../employers'
import { account, restoreAccount } from '../stores/session'

const route = useRoute()
const uuidPattern = /^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i
const linkedJob = computed(() => typeof route.query.job === 'string' && uuidPattern.test(route.query.job) ? route.query.job : '')
const linkedSnapshot = computed(() => linkedJob.value === selectedId.value && typeof route.query.snapshot === 'string' && uuidPattern.test(route.query.snapshot) ? route.query.snapshot : undefined)
type JobFilters = Partial<Omit<JobSearch, 'view' | 'sort' | 'page' | 'page_size'>>
const view = ref<JobView>('recommended')
const sorts = ref<Record<JobView, JobSort>>({ recommended: 'relevance', all: 'relevance' })
const drafts = ref<JobFilters>({})
const filters = ref<JobFilters>({})
const results = ref<JobsResult>()
const loading = ref(true)
const listError = ref(false)
const requestedPage = ref(1)
const selectedId = ref('')
const detail = ref<JobDetailData>()
const detailLoading = ref(false)
const detailError = ref(false)
const detailRegion = ref<HTMLElement>()
const detailDialog = ref<HTMLDialogElement>()
const checkedJobs = ref<string[]>([])
const verifying = ref(false)
const verificationProgress = ref('')
const resultRegion = ref<HTMLElement>()
const showImport = ref(false)
const importPanel = ref<HTMLElement>()
const importMode = ref<'link' | 'text'>('link')
const importDraft = ref({ link: '', text: '', title: '', company_name: '', location_text: '' })
const importing = ref(false)
const importError = ref('')
const importFallback = ref(false)
const showSave = ref(false)
const saveName = ref('')
const saving = ref(false)
const savedSearches = ref<SavedSearch[]>([])
const removing = ref<string[]>([])
const savedError = ref('')
const savedReadError = ref(false)
const bookmarkPending = ref(new Set<string>())
const bookmarkError = ref('')
const bookmarkUpdates = new Map<string, boolean>()
const csrf = computed(() => account.value?.csrf_token)
const pages = computed(() => results.value ? Math.max(1, Math.ceil(results.value.total / results.value.page_size)) : 1)
const hasFilters = computed(() => Object.keys(filters.value).length > 0)
const items = computed(() => results.value?.items ?? [])
const employerOptions = computed(() => availableEmployers(results.value?.company_facets ?? []))
const detailsVisible = computed(() => !!selectedId.value)
const splitView = computed(() => view.value === 'recommended' && detailsVisible.value)
const loginDestination = { path: '/login', query: { next: '/jobs' } }
let listRequest: AbortController | undefined
let detailRequest: AbortController | undefined
let savedRequest: AbortController | undefined
let mounted = true

const textFilters = [
  { key: 'skill', label: '技术栈' },
] as const
const queryTextFields = ['q', 'city', 'company', 'category', 'employment_type', 'degree', 'skill', 'posted_since'] as const

function normalizedFilters(input: JobFilters) {
  const next: JobFilters = {}
  for (const field of queryTextFields) {
    const value = input[field]?.trim()
    if (value) next[field] = value
  }
  if (next.category) {
    next.category = Object.keys(categoryLabels).find(key => categoryLabels[key] === next.category) ?? next.category
  }
  if (input.graduation_year) next.graduation_year = input.graduation_year
  if (input.recruitment_category) next.recruitment_category = input.recruitment_category
  if (input.verification_status) next.verification_status = input.verification_status
  if (csrf.value && input.scope && input.scope !== 'all') next.scope = input.scope
  return next
}

function query(input: JobFilters, page = 1): JobSearch {
  return { q: '', scope: 'all', ...input, view: view.value, sort: sorts.value[view.value], page, page_size: view.value === 'recommended' ? 5 : 20 }
}

async function selectJob(id: string, moveFocus = false) {
  detailRequest?.abort()
  const controller = new AbortController()
  detailRequest = controller
  selectedId.value = id
  detailLoading.value = true
  detailError.value = false
  if (moveFocus) void focusDetail()
  if (view.value === 'all') {
    await nextTick()
    detailDialog.value?.showModal()
  }
  try {
    const value = await getJob(id, csrf.value, controller.signal)
    if (!controller.signal.aborted) {
      value.saved = bookmarkUpdates.get(id) ?? value.saved
      detail.value = value
      await nextTick()
      detailRegion.value?.closest('.job-detail-container')?.scrollTo({ top: 0 })
    }
  } catch {
    if (!controller.signal.aborted) detailError.value = true
  } finally {
    if (!controller.signal.aborted) detailLoading.value = false
  }
}

async function focusDetail() {
  await nextTick()
  if (view.value === 'all' || !window.matchMedia('(min-width: 930px)').matches) {
    detailRegion.value?.focus({ preventScroll: true })
    detailRegion.value?.scrollIntoView({ block: 'start' })
  }
}

async function focusResults() {
  await nextTick()
  if (resultRegion.value) resultRegion.value.scrollTop = 0
  resultRegion.value?.focus({ preventScroll: true })
  resultRegion.value?.scrollIntoView({ block: 'start' })
}

function returnToList() {
  if (view.value === 'all') clearDetail()
  void focusResults()
}

function clearDetail() {
  detailDialog.value?.close?.()
  detailRequest?.abort()
  selectedId.value = ''
  detail.value = undefined
  detailError.value = false
  detailLoading.value = false
}

function sourceDomain(item: JobSummary) {
  const link = httpLink(item.source_url)
  return link ? new URL(link).hostname : ''
}

async function verify(mode: 'mark' | 'check', all = false) {
  const token = csrf.value
  if (!token || verifying.value) return
  verifying.value = true
  verificationProgress.value = '正在准备核验…'
  try {
    const ids = [...checkedJobs.value]
    if (all) {
      ids.length = 0
      for (let page = 1; ; page++) {
        const result = await getJobs({ q: '', scope: 'all', sort: 'relevance', view: 'all', page, page_size: 50 }, token)
        ids.push(...result.items.map(job => job.id))
        if (page * 50 >= result.total) break
      }
    }
    let completed = 0
    let unavailable = 0
    for (let start = 0; start < ids.length; start += 20) {
      const result = await verifyJobs({ job_ids: ids.slice(start, start + 20), mode }, token)
      completed += result.items.length
      unavailable += result.items.filter(item => item.status === 'unavailable').length
      verificationProgress.value = `已检查 ${completed} / ${ids.length} 个岗位`
    }
    verificationProgress.value = `核验完成，${completed - unavailable} 个已核验开放，${unavailable} 个需复核。`
    checkedJobs.value = []
    await loadJobs(requestedPage.value)
  } catch (error) {
    verificationProgress.value = failureMessage(error, '核验中断，已完成的结果已保存，可重试。')
  } finally { verifying.value = false }
}

async function toggleBookmark(job: JobSummary) {
  const token = csrf.value
  if (!token || bookmarkPending.value.has(job.id)) return
  const pending = bookmarkPending.value
  pending.add(job.id)
  bookmarkError.value = ''
  try {
    const result = await setSaved(job.id, !job.saved, token)
    if (bookmarkPending.value !== pending || !canUpdateSession(token)) return
    bookmarkUpdates.set(job.id, result.saved)
    const row = items.value.find(item => item.id === job.id)
    if (row) row.saved = result.saved
    if (detail.value?.id === job.id) detail.value.saved = result.saved
  } catch (error) {
    if (bookmarkPending.value === pending && canUpdateSession(token)) {
      bookmarkError.value = failureMessage(error, '收藏操作失败，请重试。')
    }
  } finally {
    pending.delete(job.id)
  }
}

function toggleCollectedJobs() {
  const scope = filters.value.scope === 'private' ? undefined : 'private'
  drafts.value.scope = scope
  if (scope) filters.value.scope = scope
  else delete filters.value.scope
  void loadJobs()
}

async function loadJobs(page = 1, imported?: JobDetailData) {
  listRequest?.abort()
  const controller = new AbortController()
  listRequest = controller
  requestedPage.value = page
  loading.value = true
  listError.value = false
  results.value = undefined
  clearDetail()
  if (imported) {
    selectedId.value = imported.id
    detail.value = imported
  }
  try {
    const value = await getJobs(query(filters.value, page), csrf.value, controller.signal)
    if (controller.signal.aborted) return
    for (const item of value.items) item.saved = bookmarkUpdates.get(item.id) ?? item.saved
    results.value = value
    if (!imported && linkedJob.value) void selectJob(linkedJob.value)
    else if (!imported && view.value === 'recommended' && value.items[0]) void selectJob(value.items[0].id)
  } catch {
    if (!controller.signal.aborted) listError.value = true
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
}

async function changePage(page: number) {
  const request = loadJobs(page)
  const controller = listRequest
  await request
  if (!controller?.signal.aborted) void focusResults()
}

function search() {
  filters.value = normalizedFilters(drafts.value)
  void loadJobs()
}

function resetFilters() {
  drafts.value = {}
  filters.value = {}
  void loadJobs()
}

function setView(next: JobView) {
  if (view.value === next) return
  view.value = next
  void loadJobs()
}

function browserJobLabel(job: JobSummary) {
  return [job.title, job.company_name].filter(Boolean).join(' · ')
}

function failureMessage(error: unknown, fallback: string) {
  if (error instanceof ApiError && (error.status === 401 || error.code === 'INVALID_CSRF_TOKEN')) {
    void restoreAccount(true)
    return error.status === 401 ? '请登录后重试。' : '登录会话已变化，请重试。'
  }
  return fallback
}

function canUpdateSession(token: string) {
  return mounted && token === csrf.value
}

function setImportMode(mode: 'link' | 'text') {
  importMode.value = mode
  importError.value = ''
  importFallback.value = false
}

async function toggleImport() {
  showImport.value = !showImport.value
  if (!showImport.value) return
  await nextTick()
  importPanel.value?.focus({ preventScroll: true })
  importPanel.value?.scrollIntoView({ block: 'nearest' })
}

async function submitImport() {
  const token = csrf.value
  if (!token || importing.value) return
  const { link, text, title, company_name, location_text } = importDraft.value
  const linkMode = importMode.value === 'link'
  const sourceUrl = link.trim()
  const jd = text.trim()
  if (linkMode ? !sourceUrl : !jd) return
  importing.value = true
  importError.value = ''
  importFallback.value = false
  try {
    const item = await importJob({
      ...(linkMode ? { source_url: sourceUrl } : { text: jd }),
      title: title.trim() || undefined,
      company_name: company_name.trim() || undefined,
      location_text: location_text.trim() || undefined,
    }, token)
    if (!canUpdateSession(token)) return
    showImport.value = false
    importDraft.value = { link: '', text: '', title: '', company_name: '', location_text: '' }
    setImportMode('link')
    drafts.value = { scope: 'private' }
    filters.value = { scope: 'private' }
    view.value = 'recommended'
    await loadJobs(1, item)
    if (canUpdateSession(token) && selectedId.value === item.id) void focusDetail()
  } catch (error) {
    if (!canUpdateSession(token)) return
    importFallback.value = linkMode && !(error instanceof ApiError && [401, 403].includes(error.status))
    importError.value = failureMessage(error, importFallback.value
      ? '无法通过链接导入岗位。请粘贴 JD 原文重试。'
      : '岗位导入失败。请检查内容后重试。')
  } finally {
    if (canUpdateSession(token)) importing.value = false
  }
}

async function loadSavedSearches(token: string) {
  savedRequest?.abort()
  const controller = new AbortController()
  savedRequest = controller
  savedReadError.value = false
  try {
    const value = await getSavedSearches(token, controller.signal)
    if (!controller.signal.aborted && canUpdateSession(token)) savedSearches.value = value.items
  } catch {
    if (!controller.signal.aborted && canUpdateSession(token)) savedReadError.value = true
  }
}

async function submitSavedSearch() {
  const token = csrf.value
  const name = saveName.value.trim()
  if (!token || !name || saving.value) return
  saving.value = true
  savedError.value = ''
  try {
    const saved = await saveSearch(name, query(normalizedFilters(drafts.value)), token)
    if (!canUpdateSession(token)) return
    savedSearches.value = [saved, ...savedSearches.value.filter(item => item.id !== saved.id)]
    showSave.value = false
    saveName.value = ''
    void loadSavedSearches(token)
  } catch (error) {
    if (canUpdateSession(token)) savedError.value = failureMessage(error, '保存搜索失败。请重试或使用其他名称。')
  } finally {
    if (canUpdateSession(token)) saving.value = false
  }
}

function applySavedSearch(item: SavedSearch) {
  const next = normalizedFilters(item.filters)
  if (item.filters.view) view.value = item.filters.view
  if (item.filters.sort) sorts.value[view.value] = item.filters.sort
  drafts.value = { ...next }
  filters.value = next
  void loadJobs()
}

async function removeSavedSearch(id: string) {
  const token = csrf.value
  if (!token || removing.value.includes(id)) return
  removing.value = [...removing.value, id]
  savedError.value = ''
  try {
    await deleteSavedSearch(id, token)
    if (canUpdateSession(token)) {
      savedSearches.value = savedSearches.value.filter(item => item.id !== id)
      void loadSavedSearches(token)
    }
  } catch (error) {
    if (canUpdateSession(token)) savedError.value = failureMessage(error, '删除搜索失败。请重试。')
  } finally {
    if (canUpdateSession(token)) removing.value = removing.value.filter(item => item !== id)
  }
}

watch(csrf, token => {
  bookmarkUpdates.clear()
  bookmarkPending.value = new Set()
  bookmarkError.value = ''
  savedRequest?.abort()
  savedSearches.value = []
  removing.value = []
  savedError.value = ''
  savedReadError.value = false
  showSave.value = false
  saveName.value = ''
  saving.value = false
  showImport.value = false
  importDraft.value = { link: '', text: '', title: '', company_name: '', location_text: '' }
  setImportMode('link')
  importing.value = false
  if (drafts.value.scope === 'private') delete drafts.value.scope
  if (filters.value.scope === 'private') delete filters.value.scope
  if (token) void loadSavedSearches(token)
  void loadJobs()
}, { immediate: true, flush: 'sync' })
watch(linkedJob, id => {
  if (id && id !== selectedId.value) void selectJob(id)
})

onUnmounted(() => {
  detailDialog.value?.close?.()
  mounted = false
  listRequest?.abort()
  detailRequest?.abort()
  savedRequest?.abort()
})
</script>

<template>
  <section class="jobs-page" aria-labelledby="jobs-title">
    <h1 id="jobs-title" class="sr-only">岗位广场</h1>
    <div class="console-panel jobs-toolbar">
      <div class="jobs-toolbar-header">
        <div class="jobs-tabs" role="group" aria-label="岗位浏览方式">
          <button type="button" :aria-pressed="view === 'recommended'" @click="setView('recommended')">推荐岗位</button>
          <button type="button" :aria-pressed="view === 'all'" @click="setView('all')">全部岗位</button>
        </div>
        <div class="toolbar-tools">
          <RouterLink to="/research" class="job-control primary-control">跨企业深度研究 <ChevronRight :size="14" aria-hidden="true" /></RouterLink>
          <FeedbackDialog v-if="view === 'recommended'" target="recommendation" label="推荐反馈" />
          <span v-if="results" aria-live="polite" class="result-count">显示 {{ results.total }} 个{{ view === 'recommended' ? '推荐' : '' }}岗位</span>
          <RouterLink v-if="csrf" :to="{ path: '/applications', query: { tab: 'saved' } }" class="job-control saved-jobs-button">
            <Bookmark :size="14" aria-hidden="true" /> 我的收藏
          </RouterLink>
          <button v-if="csrf" type="button" class="job-control" :aria-pressed="filters.scope === 'private'" @click="toggleCollectedJobs">
            已收录岗位
          </button>
          <template v-if="csrf">
            <button type="button" class="job-control mobile-job-import" :aria-expanded="showImport" @click="toggleImport">
              <FilePlus2 :size="14" aria-hidden="true" /> 导入 JD
            </button>
            <Teleport v-if="account" to="#job-import-action" defer>
              <button type="button" class="job-control" :aria-expanded="showImport" @click="toggleImport">
                <FilePlus2 :size="14" aria-hidden="true" /> 导入 JD
              </button>
            </Teleport>
          </template>
          <RouterLink v-else :to="loginDestination" class="job-control">
            <FilePlus2 :size="14" aria-hidden="true" /> 登录后导入 JD
          </RouterLink>
        </div>
      </div>
      <form class="search-form" role="search" @submit.prevent="search" @change="search">
        <div class="primary-filters">
          <label class="search-field">
            <span class="sr-only">搜索岗位</span>
            <Search :size="15" aria-hidden="true" />
            <input v-model="drafts.q" type="search" maxlength="200" placeholder="按岗位、企业或技术栈搜索" />
          </label>
          <button type="submit" class="job-control primary-control">搜索</button>
        </div>
        <div class="filter-row">
          <label class="filter-field">
            <span class="sr-only">岗位方向</span><select v-model="drafts.category"><option :value="undefined">全部方向</option><option v-for="(label, key) in categoryLabels" :key="key" :value="key">{{ label }}</option></select>
          </label>
          <label class="filter-field">
            <span class="sr-only">城市</span>
            <select v-model="drafts.city" aria-label="城市">
              <option :value="undefined">全部城市</option>
              <option v-for="city in jobCities" :key="city" :value="city">{{ city }}</option>
              <option v-if="drafts.city && !(jobCities as readonly string[]).includes(drafts.city)" :value="drafts.city">{{ drafts.city }}（已保存条件）</option>
            </select>
          </label>
          <label class="filter-field">
            <span class="sr-only">核验状态</span>
            <select v-model="drafts.verification_status">
              <option :value="undefined">全部状态</option>
              <option v-for="(label, code) in statusLabels" :key="code" :value="code">{{ label }}</option>
            </select>
          </label>
          <label class="filter-field">
            <span class="sr-only">排序</span>
            <select v-model="sorts[view]">
              <option value="relevance">默认排序</option><option value="verified">最近核验</option>
              <option value="posted">最近发布</option>
              <option v-if="csrf" value="match">个性化匹配</option>
            </select>
          </label>
        </div>
        <div id="more-job-filters" class="filter-row extra-filters">
          <label class="filter-field">
            <span>公司</span>
            <select v-model="drafts.company" aria-label="公司">
              <option :value="undefined">全部公司</option>
              <option v-for="company in employerOptions" :key="company.value" :value="company.value">{{ company.label }}</option>
              <option v-if="drafts.company && !employerOptions.some(company => company.value === drafts.company)" :value="drafts.company">{{ drafts.company }}（已保存条件）</option>
            </select>
          </label>
          <label class="filter-field">
            <span>招聘类别</span>
            <select v-model="drafts.recruitment_category" aria-label="招聘类别">
              <option :value="undefined">全部招聘类别</option>
              <option v-for="(label, key) in recruitmentCategories" :key="key" :value="key">{{ label }}</option>
            </select>
          </label>
          <label v-for="field in textFilters" :key="field.key" class="filter-field">
            <span>{{ field.label }}</span><input v-model="drafts[field.key]" type="text" maxlength="100" :placeholder="`全部${field.label}`" />
          </label>
          <label class="filter-field">
            <span>学历</span>
            <select v-model="drafts.degree">
              <option :value="undefined">全部学历</option>
              <option v-for="(label, code) in degreeLabels" :key="code" :value="code">{{ label }}</option>
            </select>
          </label>
          <label class="filter-field">
            <span>毕业届别</span><input v-model.number="drafts.graduation_year" type="number" placeholder="不限" min="2000" max="2199" />
          </label>
          <label class="filter-field">
            <span>发布起始日期</span><input v-model="drafts.posted_since" type="date" />
          </label>
        </div>
        <div class="filter-actions">
          <span class="filter-hint">筛选条件选择后自动更新结果</span>
          <div>
            <button type="button" class="job-link" @click="resetFilters">重置筛选</button>
            <button v-if="csrf" type="button" class="job-link" :aria-expanded="showSave" @click="showSave = !showSave">保存搜索</button>
            <RouterLink v-else :to="loginDestination" class="job-link">登录后保存搜索</RouterLink>
          </div>
        </div>
      </form>

      <div v-if="csrf && (showSave || savedError || savedReadError || savedSearches.length)" class="saved-tools">
        <form v-if="showSave" class="save-form" @submit.prevent="submitSavedSearch">
          <label class="filter-field"><span>搜索名称</span><input v-model="saveName" maxlength="100" required /></label>
          <button type="submit" class="job-control primary-control" :disabled="saving">保存</button>
        </form>
        <p v-if="savedError" role="alert" class="toolbar-error">{{ savedError }}</p>
        <div v-if="savedReadError" class="toolbar-error" role="alert">
          已保存的搜索加载失败。<button type="button" class="job-link" @click="loadSavedSearches(csrf)">重试</button>
        </div>
        <div v-if="savedSearches.length" class="saved-list">
          <span>已保存的搜索</span>
          <ul aria-label="已保存的搜索">
            <li v-for="item in savedSearches" :key="item.id">
              <button type="button" class="job-link" @click="applySavedSearch(item)">{{ item.name }}</button>
              <button type="button" class="remove-search" :aria-label="`删除${item.name}`" :disabled="removing.includes(item.id)" @click="removeSavedSearch(item.id)">
                <X :size="13" aria-hidden="true" />
              </button>
            </li>
          </ul>
        </div>
      </div>

      <section v-if="showImport && csrf" ref="importPanel" class="import-panel" aria-labelledby="import-title" tabindex="-1">
        <h2 id="import-title">导入岗位</h2>
        <div class="import-tabs" role="group" aria-label="导入方式">
          <button type="button" class="job-control" :aria-pressed="importMode === 'link'" :disabled="importing" @click="setImportMode('link')">岗位链接</button>
          <button type="button" class="job-control" :aria-pressed="importMode === 'text'" :disabled="importing" @click="setImportMode('text')">粘贴文本</button>
        </div>
        <form class="import-form" @submit.prevent="submitImport">
          <label v-if="importMode === 'link'" class="filter-field">
            <span>岗位链接</span><input v-model="importDraft.link" type="url" maxlength="2048" placeholder="https://" required />
          </label>
          <label v-else class="filter-field">
            <span>JD 原文</span><textarea v-model="importDraft.text" rows="5" minlength="10" maxlength="60000" required />
          </label>
          <details>
            <summary>补充岗位信息（选填）</summary>
            <div class="filter-row extra-filters">
              <label class="filter-field"><span>岗位名称</span><input v-model="importDraft.title" maxlength="200" /></label>
              <label class="filter-field"><span>企业名称</span><input v-model="importDraft.company_name" maxlength="200" /></label>
              <label class="filter-field"><span>岗位地点</span><input v-model="importDraft.location_text" maxlength="200" /></label>
            </div>
          </details>
          <p v-if="importError" class="toolbar-error" role="alert">{{ importError }}</p>
          <div class="import-actions">
            <button type="submit" class="job-control primary-control" :disabled="importing">{{ importing ? '正在导入…' : '导入岗位' }}</button>
            <button v-if="importFallback" type="button" class="job-link" @click="setImportMode('text')">改用文本导入</button>
          </div>
        </form>
      </section>
    </div>

    <p v-if="results?.semantic_status === 'keyword_only'" class="job-notice" role="status">语义检索暂不可用，当前仅使用关键词搜索。</p>
    <p v-if="sorts[view] === 'match' && results && !results.personalized" class="job-notice">当前按通用规则排序。可在个人中心查看匹配设置并补充档案。</p>
    <p v-if="bookmarkError" class="job-notice" role="alert">{{ bookmarkError }}</p>

    <div class="jobs-workspace" :class="{ 'split-view': splitView }">
      <section ref="resultRegion" class="job-results" :aria-label="view === 'recommended' ? '推荐结果' : '全部结果'" tabindex="-1">
        <div v-if="loading" class="console-panel jobs-state" role="status">正在加载岗位…</div>
        <div v-else-if="listError" class="console-panel jobs-state" role="alert">
          <p>岗位加载失败，请重试。</p>
          <button type="button" class="job-control" @click="loadJobs(requestedPage)">重试加载岗位</button>
        </div>
        <div v-else-if="!items.length" class="console-panel jobs-state">
          <p>{{ hasFilters ? '未找到符合条件的岗位' : '暂无已同步的国内公开岗位' }}</p>
          <button v-if="hasFilters" type="button" class="job-link" @click="resetFilters">清除筛选条件</button>
          <button v-else type="button" class="job-link" @click="loadJobs()">刷新岗位</button>
        </div>

        <div v-else-if="view === 'recommended'" class="console-panel recommended-list">
          <ul>
            <li v-for="item in items" :key="item.id" class="recommended-row">
              <button
                type="button" class="recommended-card" :aria-pressed="selectedId === item.id"
                :aria-label="browserJobLabel(item)" @click="selectedId === item.id ? focusDetail() : selectJob(item.id, true)"
              >
                <span class="job-card-heading"><strong>{{ item.title }}</strong></span>
                <span class="job-meta">{{ item.company_name || '企业未披露' }}</span>
                <span class="job-meta">{{ [item.location_text, qualifications(item)].filter(Boolean).join(' · ') || '地点与资格未披露' }}</span>
                <span v-if="item.description_summary" class="job-summary">{{ jobPreview(item.description_summary) }}</span>
                <span v-if="item.skills.length" class="job-skills"><span v-for="skill in item.skills.slice(0, 4)" :key="skill">{{ skill }}</span></span>
                <span class="job-card-footer">
                  <span class="job-status" :data-status="item.verification_status">{{ statusLabels[item.verification_status] }}</span>
                  <span v-if="item.last_verified_at">核验 {{ formatJobDate(item.last_verified_at) }}</span>
                </span>
                <span class="recommendation-footer"><span>推荐指数 <strong>{{ item.recommendation?.score ?? '—' }}</strong><small> / 100</small></span><span>查看评估 <ChevronRight :size="13" aria-hidden="true" /></span></span>
              </button>
              <button v-if="csrf" type="button" class="job-control bookmark-card"
                :aria-label="`${item.saved ? '取消收藏' : '收藏岗位'} ${item.title}`" :aria-pressed="!!item.saved"
                :title="item.saved ? '取消收藏' : '收藏岗位'" :disabled="bookmarkPending.has(item.id)" @click="toggleBookmark(item)">
                <Bookmark :size="15" :fill="item.saved ? 'currentColor' : 'none'" aria-hidden="true" />
              </button>
            </li>
          </ul>
        </div>

        <div v-else class="console-panel all-list">
          <div v-if="account?.role === 'admin'" class="verification-tools">
            <label><input type="checkbox" :checked="items.length > 0 && items.every(item => checkedJobs.includes(item.id))"
              @change="checkedJobs = ($event.target as HTMLInputElement).checked ? items.map(item => item.id) : []" /> 全选本页</label>
            <span>已选 {{ checkedJobs.length }} 项</span>
            <button class="job-control" type="button" :disabled="verifying || !checkedJobs.length" @click="verify('mark')">标注已核验</button>
            <button class="job-control" type="button" :disabled="verifying || !checkedJobs.length" @click="verify('check')">核验所选链接</button>
            <button class="job-control" type="button" :disabled="verifying" @click="verify('check', true)">一键核验全部链接</button>
            <span v-if="verificationProgress" role="status">{{ verificationProgress }}</span>
          </div>
          <div class="all-row all-headers" aria-hidden="true">
            <span>岗位 / 企业 / 职责</span><span>状态与资格</span><span>核心技能</span><span>来源与核验</span><span>匹配与操作</span>
          </div>
          <ul>
            <li v-for="item in items" :key="item.id" class="all-row">
              <div class="all-title">
                <label v-if="account?.role === 'admin'" class="row-selection"><input v-model="checkedJobs" type="checkbox" :value="item.id" :aria-label="`选择 ${item.title}`" /></label>
                <button type="button" class="job-link job-title-link" @click="selectJob(item.id)">{{ item.title }}</button>
                <p>{{ item.company_name ?? '企业未披露' }}</p>
                <p class="job-summary">{{ jobPreview(item.description_summary) }}</p>
              </div>
              <div class="all-qualification"><span class="job-status" :data-status="item.verification_status">{{ statusLabels[item.verification_status] }}</span><p>{{ item.location_text ?? '地点未披露' }} · {{ qualifications(item) || '资格未披露' }}</p></div>
              <ul v-if="item.skills.length" class="job-skills" aria-label="核心技能"><li v-for="skill in item.skills.slice(0, 5)" :key="skill">{{ skill }}</li></ul>
              <span v-else class="job-meta">技能未提取</span>
              <div class="all-source">
                <p>{{ item.source_name }}</p>
                <a v-if="httpLink(item.source_url)" class="job-link" :href="httpLink(item.source_url)" target="_blank" rel="noopener noreferrer">{{ sourceDomain(item) }} ↗</a>
                <p>最近核验 {{ formatJobDate(item.last_verified_at) }}</p>
              </div>
              <div class="all-actions">
                <button v-if="csrf" type="button" class="job-control bookmark-card"
                  :aria-label="`${item.saved ? '取消收藏' : '收藏岗位'} ${item.title}`" :aria-pressed="!!item.saved"
                  :title="item.saved ? '取消收藏' : '收藏岗位'" :disabled="bookmarkPending.has(item.id)" @click="toggleBookmark(item)">
                  <Bookmark :size="15" :fill="item.saved ? 'currentColor' : 'none'" aria-hidden="true" />
                  {{ item.saved ? '已收藏' : '收藏' }}
                </button>
                <button type="button" class="job-link detail-action" :aria-label="`查看详情 ${item.title}`" @click="selectedId === item.id ? focusDetail() : selectJob(item.id, true)">
                  查看详情 <ChevronRight :size="14" aria-hidden="true" />
                </button>
              </div>
            </li>
          </ul>
        </div>

        <div v-if="results && pages > 1" class="job-pagination" aria-label="岗位分页">
          <button type="button" class="job-control" :disabled="results.page <= 1" @click="changePage(results.page - 1)">
            <ChevronLeft :size="14" aria-hidden="true" /> 上一页
          </button>
          <span>第 {{ results.page }} / {{ pages }} 页</span>
          <label v-if="view === 'all'" class="page-jump">跳至 <input type="number" min="1" :max="pages" :value="results.page" aria-label="跳转页码" @change="changePage(Math.max(1, Math.min(pages, Number(($event.target as HTMLInputElement).value) || 1)))" /> 页</label>
          <button type="button" class="job-control" :disabled="results.page >= pages" @click="changePage(results.page + 1)">
            下一页 <ChevronRight :size="14" aria-hidden="true" />
          </button>
        </div>
      </section>

      <component :is="view === 'all' ? 'dialog' : 'section'" v-if="detailsVisible" ref="detailDialog" class="job-detail-container"
        :class="{ 'job-detail-modal': view === 'all' }" :aria-label="view === 'all' ? '岗位详情弹窗' : undefined" @cancel="clearDetail">
      <div v-if="view === 'all'" class="modal-heading"><CloseButton label="关闭详情" @click="clearDetail" /></div>
      <section ref="detailRegion" class="job-detail-region" aria-label="岗位详情" :aria-busy="detailLoading" tabindex="-1">
        <button type="button" class="job-link return-results" @click="returnToList">
          <ChevronLeft :size="14" aria-hidden="true" /> {{ view === 'all' ? '返回列表' : '返回推荐列表' }}
        </button>
        <div v-if="detailLoading" class="detail-loading" role="status">正在加载岗位详情…</div>
        <div v-else-if="detailError" class="console-panel jobs-state" role="alert">
          <p>岗位详情加载失败，请重试。</p>
          <button type="button" class="job-control" @click="selectJob(selectedId)">重试加载详情</button>
        </div>
        <div v-if="detail && !detailError" :inert="detailLoading" :aria-hidden="detailLoading || undefined" :class="{ 'detail-pending': detailLoading }">
        <JobDetail :key="detail.id" :job="detail" :csrf="csrf" :initial-snapshot-id="linkedSnapshot"
          :bookmark-pending="bookmarkPending.has(detail.id)" @toggle-bookmark="toggleBookmark(detail)" />
        </div>
      </section>
      </component>
    </div>
    <ChinaCareersDirectory :expanded="results?.total === 0" :companies="results?.company_facets ?? []" />
  </section>
</template>

<style scoped>
.jobs-page, .jobs-workspace { display: grid; gap: 16px; }
.jobs-toolbar-header { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; column-gap: 12px; border-bottom: 1px solid var(--border); padding-inline: 16px; }
.jobs-tabs, .toolbar-tools, .primary-filters, .filter-actions, .filter-actions > div, .import-tabs, .import-actions, .save-form, .job-pagination { display: flex; align-items: center; gap: 10px; }
.jobs-tabs { align-self: stretch; gap: 20px; }
.jobs-tabs button { padding-block: 13px 11px; border-bottom: 2px solid transparent; color: var(--secondary); font-weight: 550; white-space: nowrap; }
.jobs-tabs button[aria-pressed='true'] { border-color: var(--brand); color: var(--brand); }
.toolbar-tools { flex-wrap: wrap; padding-block: 6px; }
.result-count { color: var(--secondary); font-size: 12px; }
.search-form { display: grid; gap: 11px; padding: 12px 16px; }
.primary-filters .search-field { position: relative; flex: 1; min-width: 0; }
.search-field svg { position: absolute; inset: 9px auto auto 9px; pointer-events: none; color: var(--secondary); }
.search-field input { padding-inline-start: 31px; }
.primary-filters .job-control { min-height: 34px; }
.filter-row { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(128px, 100%), 1fr)); gap: 8px; }
.filter-field { display: grid; gap: 4px; min-width: 0; }
.filter-field span { color: var(--secondary); font-size: 12px; }
input, select, textarea { width: 100%; min-width: 0; min-height: 33px; padding: 5px 8px; border: 1px solid var(--border); border-radius: 4px; background: var(--surface); color: var(--ink); }
textarea { resize: vertical; }
.filter-actions { justify-content: space-between; flex-wrap: wrap; }
.filter-actions > div { flex-wrap: wrap; }
.saved-tools, .import-panel { display: grid; gap: 10px; padding: 12px 16px; border-top: 1px solid var(--border); }
.save-form { align-items: flex-end; }
.save-form label { width: min(230px, 100%); }
.save-form button { flex: none; }
.saved-list, .saved-list ul { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.saved-list > span, .saved-list li { font-size: 12px; color: var(--secondary); }
.saved-list li { display: flex; max-width: 100%; align-items: center; padding: 4px 7px; background: var(--subtle); border: 1px solid var(--border); border-radius: 4px; }
.saved-list li .job-link { overflow-wrap: anywhere; }
.remove-search { display: grid; place-items: center; flex: none; padding: 2px 3px; }
.remove-search:hover { color: var(--danger); }
.import-panel h2 { font-weight: 650; }
.import-panel > p { font-size: 12px; color: var(--secondary); }
.import-panel [aria-pressed='true'] { border-color: var(--brand); color: var(--brand); background: var(--blue-light); }
.toolbar-tools .job-control[aria-pressed='true'] { border-color: var(--brand); color: var(--brand); background: var(--blue-light); }
.import-form { display: grid; gap: 8px; }
.import-form summary { cursor: pointer; color: var(--secondary); font-size: 12px; }
.extra-filters { margin-block-start: 4px; }
.toolbar-error { color: var(--danger); }
.job-notice { font-size: 12px; padding: 9px 12px; border: 1px solid #eaddbb; border-radius: 4px; color: #754c02; background: #fff9e9; }
.job-results, .job-detail-region { min-width: 0; scroll-margin-top: 69px; }
.jobs-state { display: grid; justify-items: center; gap: 9px; padding: 28px 12px; text-align: center; color: var(--secondary); }
.recommended-list { overflow: hidden; }
.recommended-list h2 { padding: 13px 16px; font-weight: 650; background: var(--subtle); }
.recommended-list > ul { max-height: min(680px, 62dvh); overflow: auto; scrollbar-width: thin; }
.recommended-row { position: relative; border-top: 1px solid var(--border); }
.recommended-card { display: grid; gap: 6px; width: 100%; overflow-wrap: anywhere; padding: 14px 43px 14px 13px; border-inline-start: 3px solid transparent; background: var(--surface); text-align: start; }
.recommended-card:hover { background: var(--subtle); }
.recommended-card[aria-pressed='true'] { border-inline-start-color: var(--brand); background: var(--blue-light); }
.recommended-card[aria-pressed='true'] strong { color: var(--brand); }
.recommended-row > .bookmark-card { position: absolute; inset: 11px 12px auto auto; }
.bookmark-card { width: 32px; padding-inline: 0; }
.bookmark-card[aria-pressed='true'] { color: var(--brand); }
.all-actions { display: flex; align-items: center; gap: 8px; }
.all-actions .bookmark-card { width: auto; padding-inline: 8px; }
.job-detail-container { min-width: 0; }
.job-detail-modal { width: min(1120px, 88vw); max-width: none; max-height: 88dvh; margin: auto; padding: 0; border: 1px solid var(--border); border-radius: 6px; background: var(--surface); color: var(--ink); overflow-y: auto; }
.job-detail-modal::backdrop { background: rgb(26 38 60 / 65%); }
.modal-heading { position: sticky; top: 0; z-index: 2; display: flex; justify-content: flex-end; padding: 9px 16px; background: var(--subtle); border-bottom: 1px solid var(--border); }
.job-detail-modal .return-results { display: none; }
.verification-tools { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; padding: 10px 16px; border-bottom: 1px solid var(--border); font-size: 12px; }
.verification-tools label { display: flex; align-items: center; gap: 5px; }
.verification-tools input, .row-selection input { width: 14px; min-height: 14px; }
.row-selection { position: absolute; top: 18px; left: 10px; }
.all-title { position: relative; padding-left: 12px; }
.all-title:has(.row-selection) { padding-left: 28px; }
.job-title-link { font-size: 14px; font-weight: 650; text-align: start; }
.all-qualification { display: grid; gap: 6px; justify-items: start; }
.page-jump { display: flex; align-items: center; gap: 5px; }
.page-jump input { width: 55px; }
.job-card-heading, .job-card-footer { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 5px; }
.job-card-heading strong, .all-title strong { font-size: 14px; font-weight: 650; }
.job-card-footer { padding-block-start: 2px; font-size: 12px; color: var(--secondary); }
.job-summary { display: -webkit-box; overflow: hidden; -webkit-box-orient: vertical; -webkit-line-clamp: 2; font-size: 13px; }
.job-meta, .all-row p { color: var(--secondary); font-size: 12px; }
.all-list ul > li + li.all-row { border-top: 1px solid var(--border); }
.all-row { display: grid; grid-template-columns: minmax(0, 1.05fr) minmax(0, 1fr); align-items: start; gap: 6px 10px; padding: 11px 12px; overflow-wrap: anywhere; }
.all-headers { display: none; }
.all-title, .all-source { display: grid; justify-items: start; gap: 2px; }
.all-source p { margin-block: 2px; }
.detail-action { justify-self: start; white-space: nowrap; }
.job-pagination { justify-content: center; flex-wrap: wrap; gap: 8px; margin-block: 12px; color: var(--secondary); font-size: 12px; }
.return-results { margin-block: 0 8px; }
@media (min-width: 1180px) {
  .mobile-job-import { display: none; }
}
@media (min-width: 680px) {
  .all-row { grid-template-columns: minmax(0, 2fr) minmax(0, 1.15fr) minmax(0, 1.35fr) minmax(0, 1.15fr) auto; align-items: center; gap: 18px; padding: 18px 16px; }
  .all-headers { display: grid; font-size: 12px; font-weight: 550; border-bottom: 1px solid var(--border); background: var(--subtle); color: var(--secondary); }
}
@media (min-width: 930px) {
  .split-view { grid-template-columns: minmax(260px, 0.3fr) minmax(0, 0.7fr); align-items: start; }
  .split-view .return-results { display: none; }
  .search-form { grid-template-columns: minmax(240px, 1.25fr) minmax(0, 1fr); align-items: end; }
  .filter-row { grid-template-columns: repeat(auto-fit, minmax(90px, 1fr)); }
  .extra-filters, .filter-actions { grid-column: 1 / -1; }
}
.jobs-toolbar { overflow: hidden; }
.jobs-toolbar-header { padding-inline: 16px; }
.jobs-tabs button { padding-block: 13px 11px; }
.search-form { padding: 14px 16px; gap: 10px; }
.search-form input, .search-form select { min-height: 34px; border-radius: 8px; padding: 5px 9px; font-size: 12px; }
.search-field input { padding-left: 36px; }
.search-field svg { top: 9px; left: 12px; }
.saved-jobs-button { color: var(--brand); border-color: #d7e4ff; background: #f3f7ff; }
.saved-jobs-button svg { color: var(--brand); }
.filter-hint { font-size: 11px; color: #8996a8; }
.recommended-list { background: transparent; border: 0; box-shadow: none; overflow: visible; }
.recommended-list h2 { background: transparent; padding: 3px 4px 14px; font-size: 13px; color: #77869b; }
.recommended-list > ul { max-height: none; overflow: visible; display: grid; gap: 10px; }
.recommended-row { border: 1px solid var(--border); border-radius: 12px; overflow: hidden; box-shadow: 0 2px 4px #172b4d04; }
.recommended-row:has([aria-pressed='true'].recommended-card) { border-color: #b5cdf7; }
.recommended-card { padding: 12px 40px 12px 14px; border: 0; gap: 5px; line-height: 1.5; }
.recommended-card[aria-pressed='true'] { background: #f8fbff; }
.job-card-heading strong { font-size: 14px; line-height: 1.45; color: #172c48; }
.recommended-card .job-summary { -webkit-line-clamp: 1; font-size: 12px; }
.recommendation-footer { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; justify-content: space-between; padding-top: 7px; margin-top: 2px; border-top: 1px solid #edf1f7; color: var(--brand); font-size: 11px; }
.recommendation-footer strong { font-size: 15px; margin-left: 4px; }
.recommendation-footer small { font-size: 10px; color: #8c9ab0; }
.recommendation-footer > span:last-child { display: flex; align-items: center; }
.job-detail-region { position: relative; }
.detail-loading { position: absolute; top: 8px; left: 50%; transform: translateX(-50%); z-index: 1; padding: 6px 12px; border: 1px solid var(--border); border-radius: 8px; background: var(--surface); color: var(--brand); white-space: nowrap; box-shadow: 0 2px 8px #172b4d12; }
.detail-pending { opacity: .5; }
.job-detail-region :deep(.detail-body) { padding: 18px; }
.job-detail-region :deep(.job-detail) { border-radius: 14px; }
.job-detail-region :deep(.title-line h2) { font-size: 19px; line-height: 1.45; }
.job-detail-region :deep(.detail-heading) { margin-bottom: 14px; }
.job-detail-region :deep(.match-panel) { padding: 14px; background: #f8faff; border-radius: 12px; border: 1px solid #e2eafa; }
.job-detail-region :deep(.source-block) { margin-block: 14px; }
@media (min-width: 930px) {
  .split-view { grid-template-columns: minmax(280px, .36fr) minmax(0, .64fr); gap: 16px; }
  .split-view > .job-detail-container { position: sticky; top: 96px; height: max(360px, calc(100dvh - 112px)); overflow-y: auto; overscroll-behavior-y: contain; scrollbar-gutter: stable; border-radius: 14px; }
  .extra-filters { grid-template-columns: repeat(6, minmax(0, 1fr)); }
}
@media (max-width: 600px) { .job-detail-region :deep(.detail-body) { padding: 16px; } .search-form { padding: 16px; } }
</style>
