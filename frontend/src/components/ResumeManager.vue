<script setup lang="ts">
import { NButton } from 'naive-ui'
import { onMounted, onUnmounted, ref } from 'vue'
import ResumeContentFields from './ResumeContentFields.vue'
import { resumeParseNotice } from './resumeParsing'
import { getResearchRun, cancelResearchRun } from '../api/research'
import { ApiError } from '../api/client'
import {
  addPersonalSkill, confirmResume, downloadResume, importResume, loadResume, loadResumes,
  loadSkills, removePersonalSkill, removeResume, uploadResume,
  type PersonalSkill, type ResumeDetail, type ResumePreview, type ResumeSummary,
  parseResumeAI,
} from '../api/resumes'
import { degreeLabels, formatJobDate } from './jobPresentation'

const props = defineProps<{ csrf: string; profileVersion: number; profileDirty: boolean; allowExternal?: boolean }>()
const emit = defineEmits<{ changed: []; activity: [value: boolean] }>()
const resumes = ref<ResumeSummary[]>([])
const skills = ref<PersonalSkill[]>([])
const text = ref('')
const selectedFile = ref<File>()
const fileInput = ref<HTMLInputElement>()
const mode = ref<'text' | 'pdf'>('pdf')
const current = ref<ResumeDetail>()
const draft = ref<ResumePreview>()
const skillText = ref('')
const skillName = ref('')
const deleteTarget = ref<string>()
const busy = ref(false)
const error = ref('')
const notice = ref('')
const useAI = ref(false)
const parsing = ref(false)
let pollTimer: ReturnType<typeof setTimeout> | undefined
let disposed = false
const terminal = new Set(['succeeded', 'failed', 'cancelled', 'budget_exceeded'])

async function pollParse(id: string, runId: string) {
  try {
    const run = await getResearchRun(runId)
    if (disposed || current.value?.id !== id || current.value.parse_run_id !== runId) return
    parsing.value = !terminal.has(run.status)
    if (parsing.value) {
      pollTimer = setTimeout(() => void pollParse(id, runId), 1500)
    } else {
      const result = await loadResume(id, props.csrf)
      if (disposed || current.value?.id !== id || current.value.parse_run_id !== runId) return
      current.value = result
      draft.value = structuredClone(result.preview)
      skillText.value = result.preview.skills?.join('、') || ''
      notice.value = resumeParseNotice(run.status, run.error_code, result.discarded_fields)
    }
  } catch (cause) {
    if (disposed || current.value?.id !== id || current.value.parse_run_id !== runId) return
    parsing.value = false
    error.value = errorMessage(cause)
    notice.value = '解析状态读取失败，请重新查看简历以继续。'
  }
}

async function startAI() {
  if (!current.value || !props.allowExternal || props.profileDirty || parsing.value) return
  const id = current.value.id
  const run = await parseResumeAI(id, props.csrf)
  current.value.parse_run_id = run.run_id
  parsing.value = true
  notice.value = 'AI 正在后台解析简历，完成后会显示可编辑预览。'
  void pollParse(id, run.run_id)
}
const statusLabels = { draft: '待确认', confirmed: '已确认', deleting: '删除待重试' }
const sources = { self_reported: '自评', resume_supported: '简历佐证', practice_completed: '练习记录', externally_verified: '外部证明' }
const experienceTypes = { project: '项目', internship: '实习', work: '工作', research: '科研', other: '其他' }

function errorMessage(cause: unknown) {
  if (cause instanceof ApiError && cause.code === 'VALIDATION_ERROR') return '请检查字段内容和长度。'
  return cause instanceof Error ? cause.message : '操作失败，请重试。'
}

async function run(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  emit('activity', true)
  error.value = ''
  notice.value = ''
  try { await action() } catch (cause) { error.value = errorMessage(cause) }
  finally { busy.value = false; emit('activity', false) }
}

async function refresh() {
  const [lists, facts] = await Promise.all([loadResumes(props.csrf), loadSkills(props.csrf)])
  resumes.value = lists.items
  skills.value = facts.items
}

function show(result: ResumeDetail, resumePolling = true) {
  clearTimeout(pollTimer)
  parsing.value = Boolean(resumePolling && result.parse_run_id && result.parse_status === 'draft')
  current.value = result
  draft.value = structuredClone(result.preview)
  skillText.value = result.preview.skills?.join('、') || ''
  if (resumePolling && result.parse_run_id && result.parse_status === 'draft') void pollParse(result.id, result.parse_run_id)
}

function chooseFile(event: Event) {
  selectedFile.value = (event.currentTarget as HTMLInputElement).files?.[0]
}

function submit() {
  void run(async () => {
    const file = selectedFile.value
    if (mode.value === 'pdf' && (!file || file.size > 4 * 1024 * 1024)) {
      throw new Error('请选择不超过 4 MiB 的 PDF 文件。')
    }
    const result = mode.value === 'pdf' && file ? await uploadResume(file, props.csrf) : await importResume(text.value.trim(), props.csrf)
    const startWithAI = Boolean(useAI.value && props.allowExternal && !props.profileDirty && result.parse_status === 'draft')
    show(result, !startWithAI)
    if (startWithAI) await startAI()
    text.value = ''
    selectedFile.value = undefined
    if (fileInput.value) fileInput.value.value = ''
    await refresh()
  })
}

function confirm() {
  const item = current.value
  const edit = draft.value
  if (!item || !edit || props.profileDirty || parsing.value) return
  void run(async () => {
    const next = {
      ...edit,
      ...Object.fromEntries(['display_name', 'phone', 'contact_email', 'current_location', 'github_url', 'gitee_url',
        'education_background', 'professional_skills', 'academic_achievements', 'awards', 'self_evaluation']
        .map(key => [key, (edit[key as keyof ResumePreview] as string | null)?.trim() || null])),
      school: edit.school?.trim() || null,
      major: edit.major?.trim() || null,
      education_level: edit.education_level || null,
      graduation_year: typeof edit.graduation_year === 'number' ? edit.graduation_year : null,
      work_experience_months: typeof edit.work_experience_months === 'number' ? edit.work_experience_months : null,
      skills: [...new Set(skillText.value.split(/[、,，\n]/).map(value => value.trim()).filter(Boolean))],
      experiences: (edit.experiences || []).map(item => ({ ...item, organization: item.organization.trim(),
        contribution: item.contribution?.trim() || null, responsibility: item.responsibility?.trim() || null,
        start_month: item.start_month || null, end_month: item.end_month || null })),
    }
    show(await confirmResume(item.id, { preview: next, profile_version: props.profileVersion }, props.csrf))
    emit('changed')
    notice.value = '已确认并更新档案。'
    await refresh()
  })
}

function remove(item: ResumeSummary) {
  if (props.profileDirty) return
  void run(async () => {
    try { await removeResume(item.id, props.csrf) }
    catch (cause) {
      if (current.value?.id === item.id) current.value = draft.value = undefined
      emit('changed')
      await refresh()
      throw cause
    }
    if (current.value?.id === item.id) current.value = draft.value = undefined
    deleteTarget.value = undefined
    emit('changed')
    await refresh()
    notice.value = '简历及相关派生记录已删除。'
  })
}

function updateSkill(name: string, id?: string) {
  if (props.profileDirty) return
  void run(async () => {
    if (id) await removePersonalSkill(id, props.csrf)
    else if (name.trim()) await addPersonalSkill(name.trim(), props.csrf)
    skillName.value = ''
    emit('changed')
    await refresh()
  })
}

onMounted(() => run(refresh))
onUnmounted(() => { disposed = true; clearTimeout(pollTimer) })
</script>

<template>
  <section class="console-panel resume-panel" aria-labelledby="resume-title">
    <h2 id="resume-title" class="panel-header">简历与技能证据</h2>
    <div class="profile-body">
      <p class="resume-help">上传 PDF 后提取个人信息，支持校对编辑，确认后才更新档案。扫描件请粘贴文字或手动填写。</p>
      <p v-if="profileDirty" class="resume-help">请先保存正在编辑的档案，再确认简历或修改技能。</p>
      <p v-if="error" role="alert" class="account-error">{{ error }}</p>
      <p v-if="notice" role="status" class="account-notice">{{ notice }}</p>
      <form class="resume-form" @submit.prevent="submit">
        <div class="resume-actions" role="group" aria-label="简历导入方式">
          <button type="button" class="job-control" :aria-pressed="mode === 'pdf'" @click="mode = 'pdf'">上传 PDF</button>
          <button type="button" class="job-control" :aria-pressed="mode === 'text'" @click="mode = 'text'">粘贴简历</button>
        </div>
        <label v-if="mode === 'pdf'" class="resume-field">
          PDF 简历（最多 4 MiB）
          <input ref="fileInput" type="file" accept=".pdf,application/pdf" required @change="chooseFile">
        </label>
        <label v-else class="resume-field">简历文本<textarea v-model="text" rows="5" maxlength="60000" minlength="5" required /></label>
        <label class="study-check"><input v-model="useAI" type="checkbox" :disabled="!allowExternal || profileDirty"> 本次使用 DeepSeek 智能提取（发送脱敏履历片段）</label>
        <p v-if="!allowExternal || profileDirty" class="resume-help">使用 AI 前，请先勾选并保存上方的第三方简历处理授权。</p>
        <NButton attr-type="submit" type="primary" :disabled="busy">解析简历</NButton>
      </form>

      <ul v-if="resumes.length" class="resume-list" aria-label="我的简历">
        <li v-for="item in resumes" :key="item.id">
          <div><strong>{{ item.file_name }}</strong> <small>{{ statusLabels[item.parse_status] }} · {{ formatJobDate(item.created_at) }}</small></div>
          <div class="resume-actions">
            <template v-if="item.parse_status !== 'deleting'">
              <button type="button" class="job-link" :disabled="busy" @click="run(async () => show(await loadResume(item.id, csrf)))">查看</button>
              <button type="button" class="job-link" :disabled="busy" @click="run(() => downloadResume(item.id, item.file_name, csrf))">下载</button>
            </template>
            <button v-if="deleteTarget !== item.id" type="button" class="job-link" :disabled="busy" @click="deleteTarget = item.id">{{ item.parse_status === 'deleting' ? '重试删除' : '删除简历' }}</button>
            <template v-else>
              <button type="button" class="job-link" :disabled="busy || profileDirty" @click="remove(item)">确认删除</button>
              <button type="button" class="job-link" :disabled="busy" @click="deleteTarget = undefined">取消</button>
            </template>
          </div>
        </li>
      </ul>

      <form v-if="current && draft" class="resume-form preview-form" @submit.prevent="confirm">
        <h3>简历预览 · {{ statusLabels[current.parse_status] }}</h3>
        <p v-if="parsing" role="status">AI 正在后台解析，请稍候…</p>
        <NButton v-if="parsing && current.parse_run_id" size="small" :disabled="busy" @click="run(async () => { await cancelResearchRun(current!.parse_run_id!, csrf); await pollParse(current!.id, current!.parse_run_id!) })">取消 AI 解析</NButton>
        <NButton v-else-if="current.parse_status === 'draft' && allowExternal" size="small" :disabled="busy || profileDirty" @click="run(startAI)">使用 AI 重新提取</NButton>
        <fieldset class="resume-grid" :disabled="busy || parsing || current.parse_status !== 'draft'">
          <div class="resume-experience"><ResumeContentFields v-model="draft" /></div>
          <label class="resume-field">学校<input v-model="draft.school" maxlength="100"></label>
          <label class="resume-field">专业<input v-model="draft.major" maxlength="100"></label>
          <label class="resume-field">学历<select v-model="draft.education_level" aria-label="学历"><option :value="null">未填写</option><option v-for="(label, value) in degreeLabels" :key="value" :value="value">{{ label }}</option></select></label>
          <label class="resume-field">毕业年份<input v-model.number="draft.graduation_year" type="number" min="1900" max="2199"></label>
          <label class="resume-field">工作经验月数<input v-model.number="draft.work_experience_months" type="number" min="0" max="720"></label>
          <label class="resume-field">预览技能<input v-model="skillText" placeholder="用顿号分隔"><small>新补充的技能按自评记录。</small></label>
          <div v-for="(experience, index) in draft.experiences" :key="index" class="resume-experience">
            <label class="resume-field">经历类型<select v-model="experience.kind"><option v-for="(label, value) in experienceTypes" :key="value" :value="value">{{ label }}</option></select></label>
            <label class="resume-field">机构或项目<input v-model="experience.organization" maxlength="100" required></label>
            <label class="resume-field">职责<input v-model="experience.responsibility" maxlength="100"></label>
            <label class="resume-field">开始月份<input v-model="experience.start_month" type="month" min="1900-01" max="2199-12"></label>
            <label class="resume-field">结束月份<input v-model="experience.end_month" type="month" min="1900-01" max="2199-12"></label>
            <label class="resume-field">贡献<textarea v-model="experience.contribution" rows="2" maxlength="2000" /></label>
            <button type="button" class="job-link" @click="draft.experiences?.splice(index, 1)">移除经历</button>
          </div>
          <button v-if="(draft.experiences?.length ?? 0) < 20" type="button" class="job-link" @click="draft.experiences = [...draft.experiences || [], { kind: 'project', organization: '' }]">添加项目经历</button>
        </fieldset>
        <NButton v-if="current.parse_status === 'draft'" attr-type="submit" type="primary" :disabled="busy || profileDirty || parsing">确认写入档案</NButton>
      </form>

      <div class="resume-form">
        <h3>个人技能证据</h3>
        <form class="resume-actions" @submit.prevent="updateSkill(skillName)">
          <label class="resume-field">自评技能<input v-model="skillName" required maxlength="100" placeholder="例如 TypeScript"></label>
          <NButton attr-type="submit" :disabled="busy || profileDirty">添加自评</NButton>
        </form>
        <ul v-if="skills.length" class="resume-list" aria-label="技能清单">
          <li v-for="skill in skills" :key="skill.id"><span>{{ skill.skill_name }} · {{ sources[skill.evidence_type] }}</span><button type="button" class="job-link" :disabled="busy || profileDirty" @click="updateSkill('', skill.id)">移除技能</button></li>
        </ul>
      </div>
    </div>
  </section>
</template>

<style scoped>
.resume-panel { margin-top: 16px; }
.resume-help, small { color: var(--secondary); font-size: 12px; }
.resume-form { display: grid; gap: 10px; margin-top: 14px; justify-items: start; }
.resume-field { display: grid; gap: 4px; width: 100%; font-size: 13px; }
.resume-field input, .resume-field textarea, .resume-field select { border: 1px solid var(--border); border-radius: 4px; padding: 6px 8px; width: 100%; background: white; }
.resume-actions { display: flex; align-items: end; gap: 8px; flex-wrap: wrap; }
.resume-actions [aria-pressed='true'] { color: var(--brand); border-color: var(--brand); }
.resume-list, .resume-grid { width: 100%; }
.resume-list li { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 8px; padding: 8px 0; border-bottom: 1px solid var(--border); }
.resume-grid { display: grid; gap: 10px; grid-template-columns: repeat(auto-fit, minmax(min(180px, 100%), 1fr)); }
.resume-experience { grid-column: 1/-1; border: 1px solid var(--border); padding: 8px; display: grid; gap: 8px; }
.resume-form h3 { font-size: 14px; font-weight: 600; }
</style>
