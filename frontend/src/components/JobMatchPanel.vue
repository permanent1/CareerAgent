<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'
import { analyzeMatch, loadMatchHistory, type MatchResult } from '../api/resumes'
import { getProfile } from '../api/account'
import { formatJobDate } from './jobPresentation'

const props = defineProps<{ jobId: string; snapshotId: string; csrf?: string }>()
const selected = ref<MatchResult>()
const history = ref<MatchResult[]>()
const busy = ref(false)
const error = ref('')
const showHistory = ref(false)
const eligibility = { eligible: '符合已识别条件', ineligible: '不符合已识别条件', unknown: '信息不足' }
const sources = { self_reported: '自评', resume_supported: '简历佐证', practice_completed: '练习记录', externally_verified: '外部证明' }

async function run(mode: 'analyze' | 'history' | 'restore') {
  if (!props.csrf || busy.value) return
  busy.value = true
  error.value = ''
  try {
    if (mode === 'analyze') {
      selected.value = await analyzeMatch(props.jobId, props.csrf)
      if (showHistory.value) history.value = (await loadMatchHistory(props.jobId, props.csrf)).items
    } else {
      if (mode === 'restore') {
        const [matches, profile] = await Promise.all([
          loadMatchHistory(props.jobId, props.csrf), getProfile(props.csrf),
        ])
        history.value = matches.items
        selected.value = matches.items.find(item => item.snapshot_id === props.snapshotId && item.profile_version === profile.profile_version)
      } else {
        history.value = (await loadMatchHistory(props.jobId, props.csrf)).items
        showHistory.value = true
      }
    }
  } catch (cause) {
    if (mode !== 'restore') error.value = cause instanceof Error ? cause.message : '无法获取匹配结果，请重试。'
  } finally { busy.value = false }
}
onMounted(async () => {
  await run('restore')
  if (props.csrf && !selected.value) await run('analyze')
})
</script>

<template>
  <section class="match-panel" aria-label="岗位匹配">
    <div class="match-bar">
      <h3>岗位与档案匹配</h3>
      <div v-if="csrf" class="match-actions">
        <button class="job-control" type="button" :disabled="busy" @click="run('analyze')">{{ selected ? '重新匹配' : '分析匹配' }}</button>
        <button class="job-link" type="button" :disabled="busy" @click="run('history')">匹配历史</button>
      </div>
      <RouterLink v-else class="job-link" :to="{ path: '/login', query: { next: '/jobs' } }">登录后分析</RouterLink>
    </div>
    <p v-if="error" role="alert" class="account-error">{{ error }}</p>
    <p v-if="busy" role="status">正在读取匹配结果…</p>
    <p v-else-if="!selected" class="match-empty">{{ csrf ? '点击「分析匹配」，查看 JD 要求、档案证据与技能待补项。' : '登录后可根据你的档案核对岗位要求与技能。' }}</p>
    <template v-if="selected">
      <div class="match-status" aria-live="polite">
        <div>
          <p class="version">技能证据覆盖</p>
          <strong v-if="selected.match_score != null" class="score">{{ selected.match_score }}%</strong>
          <span v-else class="score-unavailable">暂无覆盖率</span>
          <span class="eligibility" :data-status="selected.eligibility">{{ eligibility[selected.eligibility] }}</span>
        </div>
        <p class="version match-version">档案 v{{ selected.profile_version }} · {{ formatJobDate(selected.calculated_at, true) }}<br />
          {{ selected.snapshot_id === snapshotId ? '当前快照' : '历史快照' }} · {{ selected.snapshot_id.slice(0, 8) }}</p>
      </div>
      <div v-if="selected.reasons.length">
        <h4>硬性条件核查</h4>
        <div class="match-table">
          <table aria-label="硬性条件核查">
            <thead><tr><th scope="col">条件项</th><th scope="col">JD 依据</th><th scope="col">档案证据</th><th scope="col">判定</th></tr></thead>
            <tbody>
              <tr v-for="check in selected.reasons" :key="check.field">
                <th scope="row">{{ check.label }}</th>
                <td>{{ check.jd_excerpt || '未识别到明确条件' }}</td>
                <td>{{ check.profile_evidence || '未填写' }}</td>
                <td><span class="eligibility" :data-status="check.status">{{ eligibility[check.status] }}</span></td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
      <div class="match-evidence">
        <section class="evidence-card">
          <h4>JD 技能与档案证据</h4>
          <ul v-if="selected.skills.length" class="skill-evidence">
            <li v-for="skill in selected.skills" :key="skill.name">
              <div class="skill-heading">
                <strong>{{ skill.name }}</strong>
                <span :class="{ covered: skill.source || skill.experience_evidence }">{{ skill.source ? sources[skill.source] : skill.experience_evidence ? '档案经历' : '档案暂无记录' }}</span>
              </div>
              <p v-if="skill.jd_excerpt">JD 提及 {{ skill.jd_excerpt }}</p>
              <p v-if="skill.experience_evidence">档案经历 {{ skill.experience_evidence.organization }} · {{ skill.experience_evidence.excerpt }}</p>
            </li>
          </ul>
          <p v-else class="version">当前岗位资料尚未提取到可比对的技能。</p>
        </section>
        <section class="evidence-card">
          <h4>平台学习建议</h4>
          <p v-if="selected.skill_gaps.length" class="version">可补充已有项目或简历证据，也可将这些技术作为学习方向。</p>
          <p v-else class="version">{{ selected.skills.length ? '档案已有本次识别到的技能证据。' : '可先查看岗位资料或打开岗位知识。' }}</p>
          <ul v-if="selected.skill_gaps.length" class="job-skills suggested-skills">
            <li v-for="gap in selected.skill_gaps" :key="gap">{{ gap }}</li>
          </ul>
          <RouterLink class="job-link" :to="{ path: '/learn', query: { job: jobId, snapshot: selected.snapshot_id } }">查看岗位知识</RouterLink>
        </section>
      </div>
    </template>
    <div v-if="showHistory && history" class="match-breakdown">
      <p v-if="!history.length">暂无匹配记录。</p>
      <ul v-else aria-label="匹配历史版本">
        <li v-for="entry in history" :key="entry.id">
          <button class="job-link" type="button" @click="selected = entry">
            档案 v{{ entry.profile_version }} · {{ eligibility[entry.eligibility] }} · {{ formatJobDate(entry.calculated_at, true) }}
          </button>
        </li>
      </ul>
    </div>
  </section>
</template>

<style scoped>
.match-bar, .match-actions, .match-status, .skill-heading { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.match-bar, .match-status, .skill-heading { justify-content: space-between; }
.match-panel, .match-breakdown { display: grid; gap: 12px; }
.match-panel h3, .match-panel h4 { font-size: 14px; font-weight: 650; }
.match-status, .match-empty { padding: 14px; border-radius: 4px; border: 1px solid #c8d7f8; background: #f5f8ff; }
.match-status .score { color: var(--brand); font-size: 22px; margin-inline-end: 8px; }
.score-unavailable { margin-inline-end: 8px; }
.version, .skill-evidence p, .match-empty { color: var(--secondary); font-size: 12px; }
.eligibility { display: inline-block; padding: 2px 6px; border-radius: 4px; background: #eef1f5; color: var(--secondary); font-size: 12px; }
.eligibility[data-status='eligible'] { background: #e7f7ef; color: #126245; }
.eligibility[data-status='ineligible'] { background: #fceae8; color: #8a352f; }
.match-table { margin-top: 8px; border: 1px solid var(--border); border-radius: 4px; }
.match-table table { width: 100%; table-layout: fixed; border-collapse: collapse; text-align: start; }
.match-table thead th:first-child, .match-table thead th:last-child { width: 19%; }
.match-table th, .match-table td { padding: 8px; text-align: start; vertical-align: top; }
.match-table thead { background: var(--subtle); }
.match-table th { font-weight: 550; }
.match-table td { color: var(--secondary); }
.match-table tbody tr, .match-breakdown li { border-top: 1px solid var(--border); }
.match-breakdown li { padding: 6px 0; }
.match-evidence { display: grid; gap: 12px; }
.evidence-card { display: grid; gap: 8px; align-content: start; padding: 12px; border: 1px solid var(--border); border-radius: 4px; }
.skill-evidence li { padding: 7px 0; border-bottom: 1px dashed var(--border); }
.skill-evidence li:last-child { border-bottom: 0; }
.skill-heading span { color: var(--secondary); font-size: 12px; }
.skill-heading .covered { color: var(--success); }
.suggested-skills li { background: #e7f6f6; color: #007681; }
@media (min-width: 700px) {
  .match-evidence { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .match-version { text-align: end; }
}
</style>
