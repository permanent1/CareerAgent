<script setup lang="ts">
import AccountPrivacy from '../components/AccountPrivacy.vue'
import { NButton } from 'naive-ui'
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { getProfile, saveProfile, type Experience, type Profile } from '../api/account'
import { ApiError } from '../api/client'
import ResumeManager from '../components/ResumeManager.vue'
import ResumeContentFields from '../components/ResumeContentFields.vue'
import { categoryLabels } from '../components/jobPresentation'
import { account, restoreAccount, setAccount } from '../stores/session'

const route = useRoute()
const router = useRouter()
const profile = ref<Profile | null>(null)
const cityOptions = ['北京', '上海', '广州', '深圳', '杭州']
const recruitmentOptions = { internship: '实习', campus: '校招', experienced: '社招', other: '其他' } as const
const locationOptions = computed(() => [...new Set([...cityOptions, ...profile.value?.preferred_locations || []])])
const directionOptions = computed(() => [...new Set([...Object.keys(categoryLabels), ...profile.value?.target_categories || []])])
const busy = ref(false)
const resumeBusy = ref(false)
const loading = ref(true)
const fault = ref('')
const saved = ref(false)
const conflicted = ref(false)
const currentDraft = computed(() => JSON.stringify(profile.value))
const baseline = ref('')
const editor = new AbortController()
const types = {
  project: '项目', internship: '实习', work: '工作', research: '科研', other: '其他',
}
let nextExperienceKey = 0
const experienceKeys = ref<number[]>([])

async function handleFault(error: unknown) {
  if (error instanceof ApiError && error.status === 401) {
    setAccount(null)
    await router.replace({ path: '/login', query: { next: route.fullPath } })
    return
  }
  if (error instanceof ApiError && error.code === 'INVALID_CSRF_TOKEN') {
    await restoreAccount(true)
    if (editor.signal.aborted) return
  }
  conflicted.value = error instanceof ApiError && error.status === 409
  fault.value = error instanceof ApiError && error.code !== 'VALIDATION_ERROR'
    ? error.message
    : '请检查必填项、年份、经历时间，以及每项填写长度。'
}

function loadDraft(result: Profile) {
  profile.value = { ...result, experiences: result.experiences || [],
    preferred_locations: result.preferred_locations || [], target_categories: result.target_categories || [],
    target_recruitment_types: result.target_recruitment_types || (result.target_recruitment_type ? [result.target_recruitment_type] : []) }
  experienceKeys.value = (result.experiences || []).map(() => nextExperienceKey++)
  baseline.value = currentDraft.value
}

async function reloadProfile() {
  if (busy.value || !account.value) return
  loading.value = true
  saved.value = false
  fault.value = ''
  conflicted.value = false
  try {
    const result = await getProfile(account.value.csrf_token, editor.signal)
    if (!editor.signal.aborted) loadDraft(result)
  } catch (error) {
    if (!editor.signal.aborted) await handleFault(error)
  } finally {
    loading.value = false
  }
}

function addExperience() {
  if (!profile.value?.experiences || profile.value.experiences.length >= 20) return
  profile.value.experiences.push({ kind: 'project', organization: '' })
  experienceKeys.value.push(nextExperienceKey++)
}

function removeExperience(index: number) {
  profile.value?.experiences?.splice(index, 1)
  experienceKeys.value.splice(index, 1)
}

function optionalText(value: string | null | undefined) {
  return value?.trim() || null
}

async function save() {
  if (busy.value || resumeBusy.value || !profile.value || !account.value) return
  const current = profile.value
  busy.value = true
  fault.value = ''
  saved.value = false
  conflicted.value = false
  try {
    const experiences: Experience[] = (current.experiences || []).map(item => ({
      kind: item.kind,
      organization: item.organization.trim(),
      responsibility: optionalText(item.responsibility),
      start_month: optionalText(item.start_month),
      end_month: optionalText(item.end_month),
      contribution: optionalText(item.contribution),
    }))
    const result = await saveProfile({
      ...current,
      ...Object.fromEntries(['phone', 'contact_email', 'current_location', 'github_url', 'gitee_url',
        'education_background', 'professional_skills', 'academic_achievements', 'awards', 'self_evaluation']
        .map(key => [key, optionalText(current[key as keyof Profile] as string | null)])),
      display_name: optionalText(current.display_name),
      school: optionalText(current.school),
      major: optionalText(current.major),
      graduation_year: typeof current.graduation_year === 'number' ? current.graduation_year : null,
      work_experience_months: typeof current.work_experience_months === 'number' ? current.work_experience_months : null,
      preferred_locations: current.preferred_locations,
      target_categories: current.target_categories,
      experience_summary: optionalText(current.experience_summary),
      experiences,
    }, account.value.csrf_token)
    if (editor.signal.aborted) return
    loadDraft(result)
    saved.value = true
  } catch (error) {
    if (!editor.signal.aborted) await handleFault(error)
  } finally {
    busy.value = false
  }
}

onMounted(reloadProfile)
onUnmounted(() => editor.abort())
</script>

<template>
  <div class="profile-workspace">
  <section class="console-panel profile-main" aria-labelledby="profile-title">
    <header class="panel-header flex flex-wrap items-center justify-between gap-2">
      <div><p class="eyebrow">YOUR CAREER PROFILE</p><h1 id="profile-title">个人求职档案</h1><p class="page-description">让每一段经历成为你的优势，完善档案，发现更合适的机会。</p></div>
      <span v-if="profile" class="text-xs font-normal text-[var(--secondary)]">
        版本 {{ profile.profile_version }}
      </span>
    </header>
    <div v-if="loading || !profile" class="profile-body" aria-live="polite">
      <p v-if="loading">正在载入个人档案…</p>
      <template v-else>
        <p role="alert" class="account-error">{{ fault }}</p>
        <NButton class="mt-3" @click="reloadProfile">重新读取</NButton>
      </template>
    </div>
    <form v-else class="profile-body" @submit.prevent="save">
      <fieldset class="profile-section" :disabled="busy || resumeBusy">
        <legend>第一部分 · 简历内容</legend>
        <p class="text-sm text-[var(--secondary)]">可手动填写，也可在下方上传 PDF，解析并核对后写入。联系邮箱仅用于求职档案。</p>
        <ResumeContentFields v-model="profile" />
      </fieldset>
      <fieldset class="profile-section" :disabled="busy || resumeBusy">
        <legend>学历与匹配信息</legend>
        <div class="profile-fields">
          <label><span>学校</span><input v-model="profile.school" maxlength="100"></label>
          <label><span>最高学历</span>
            <select v-model="profile.education_level">
              <option :value="null">未填写</option>
              <option value="associate">专科</option>
              <option value="bachelor">本科</option>
              <option value="master">硕士</option>
              <option value="doctorate">博士</option>
              <option value="other">其他</option>
            </select>
          </label>
          <label><span>专业</span><input v-model="profile.major" maxlength="100"></label>
          <label><span>毕业年份</span>
            <input v-model.number="profile.graduation_year" type="number" min="1900" max="2199">
          </label>
          <label><span>工作经验月数</span><input v-model.number="profile.work_experience_months" type="number" min="0" max="720"></label>
        </div>
      </fieldset>
      <fieldset class="profile-section" :disabled="busy || resumeBusy">
        <legend>第二部分 · 求职意向</legend>
        <fieldset class="preference-group"><legend>意向城市（可多选）</legend>
          <label v-for="city in locationOptions" :key="city"><input v-model="profile.preferred_locations" type="checkbox" :value="city">{{ city }}</label>
        </fieldset>
        <fieldset class="preference-group"><legend>意向方向（可多选）</legend>
          <label v-for="direction in directionOptions" :key="direction"><input v-model="profile.target_categories" type="checkbox" :value="direction">{{ categoryLabels[direction] || direction }}</label>
        </fieldset>
        <fieldset class="preference-group"><legend>意向类型（可多选）</legend>
          <label v-for="(label, value) in recruitmentOptions" :key="value"><input v-model="profile.target_recruitment_types" type="checkbox" :value="value">{{ label }}</label>
        </fieldset>
      </fieldset>
      <fieldset class="profile-section" :disabled="busy || resumeBusy">
        <legend>项目与实习经历</legend>
        <div class="experience-toolbar">
          <span v-if="!profile.experiences?.length">暂无经历。</span>
          <NButton size="small" :disabled="(profile.experiences?.length || 0) >= 20" @click="addExperience">
            添加经历
          </NButton>
        </div>
        <div v-for="(entry, index) in profile.experiences" :key="experienceKeys[index]" class="experience">
          <div class="experience-toolbar">
            <h2>经历 {{ index + 1 }}</h2>
            <NButton size="small" @click="removeExperience(index)">移除经历 {{ index + 1 }}</NButton>
          </div>
          <div class="profile-fields">
            <label><span>经历类型</span>
              <select v-model="entry.kind">
                <option v-for="(name, key) in types" :key="key" :value="key">{{ name }}</option>
              </select>
            </label>
            <label><span>机构或项目名</span><input v-model="entry.organization" maxlength="100" required></label>
            <label><span>职责</span><input v-model="entry.responsibility" maxlength="100"></label>
            <label><span>开始月份</span><input v-model="entry.start_month" type="month" min="1900-01" max="2199-12"></label>
            <label><span>结束月份</span><input v-model="entry.end_month" type="month" min="1900-01" max="2199-12"></label>
            <label class="span-fields"><span>贡献和成果</span>
              <textarea v-model="entry.contribution" rows="2" maxlength="2000"></textarea>
            </label>
          </div>
        </div>
        <label class="profile-summary">
          <span>经历概述</span><textarea v-model="profile.experience_summary" rows="3" maxlength="2000"></textarea>
        </label>
      </fieldset>
      <fieldset class="profile-section privacy-options" :disabled="busy || resumeBusy">
        <legend>隐私与匹配设置</legend>
        <label><input v-model="profile.personalized_matching" type="checkbox"> 使用档案进行个性化岗位排序</label>
        <label><input v-model="profile.collaborative_recommendations" type="checkbox"> 允许共享岗位的收藏与投递交互参与协同推荐</label>
        <p class="form-help">默认关闭。启用后，仅公开或成员共享岗位的交互参与聚合推荐；私有导入不会参与，不向他人展示你的记录。关闭个性化排序或本项授权后停止参与。</p>
        <label><input v-model="profile.skills_in_matching" type="checkbox"> 允许技能资料用于岗位匹配</label>
        <label><input v-model="profile.allow_external_resume_processing" type="checkbox"> 允许使用第三方 AI 处理必要的脱敏简历片段</label>
        <p>联系方式在本站提取。勾选并保存后，可逐次授权 DeepSeek 提取脱敏的教育、技能和经历片段；此授权可随时撤回。</p>
      </fieldset>
      <div class="profile-actions">
        <p v-if="fault" role="alert" class="account-error">{{ fault }}</p>
        <p v-if="saved" role="status" class="account-notice">档案已保存。</p>
        <NButton v-if="conflicted" :disabled="busy || resumeBusy" @click="reloadProfile">读取最新档案并覆盖当前编辑</NButton>
        <NButton type="primary" attr-type="submit" :loading="busy" :disabled="busy || resumeBusy || conflicted">保存档案</NButton>
      </div>
    </form>
  </section>
  <ResumeManager v-if="account && profile" :csrf="account.csrf_token" :profile-version="profile.profile_version"
    :allow-external="profile.allow_external_resume_processing"
    :profile-dirty="currentDraft !== baseline || busy || loading" @activity="resumeBusy = $event" @changed="reloadProfile" />
  <AccountPrivacy v-if="account" />
  </div>
</template>

<style scoped>
.preference-group { display: flex; flex-wrap: wrap; gap: 12px 20px; margin-block: 12px; padding: 10px 0; }
.preference-group legend { font-size: 13px; margin-bottom: 8px; }
.preference-group label { display: inline-flex; align-items: center; gap: 7px; font-size: 13px; }
.profile-workspace { display: grid; grid-template-columns: minmax(0, 1.45fr) minmax(0, 1fr); gap: 16px; align-items: start; }
.profile-main { grid-column: 1/-1; border: 0; background: transparent; }
.profile-main > header { border: 0; background: transparent; padding: 4px 0 14px; }
.profile-main h1 { font-size: 21px; margin-block: 5px 8px; }
form.profile-body { padding: 0; grid-template-columns: minmax(0, 1.45fr) minmax(0, 1fr); gap: 16px; align-items: start; }
form.profile-body > fieldset { grid-column: 1; padding: 16px; border-radius: 14px; background: white; }
form.profile-body > .privacy-options { grid-column: 2; grid-row: 1 / span 4; }
.privacy-options label { padding-block: 10px; border-bottom: 1px solid var(--border); display: flex; gap: 10px; align-items: start; line-height: 1.6; }
.privacy-options input { margin-top: 5px; }
.privacy-options p { padding-top: 12px; line-height: 1.6; font-size: 12px; }
.profile-actions { grid-column: 1; }
.profile-workspace :deep(.resume-panel) { margin-top: 0; }
@media (max-width: 950px) { .profile-workspace, form.profile-body { grid-template-columns: minmax(0, 1fr); } form.profile-body > .privacy-options { grid-column: 1; grid-row: auto; } }
</style>
