<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import type { QuickAnswer, ResearchEvidence, ResearchReport, ResearchSource } from '../api/research'
import { formatJobDate, httpLink, statusLabels } from './jobPresentation'
import JobActions from './JobActions.vue'
import ResearchDecisionView from './ResearchDecisionView.vue'

const props = defineProps<{ report?: ResearchReport; answer?: QuickAnswer; partial: ResearchSource[] }>()
const samples = computed(() => props.report?.sources ?? (props.answer ? [props.answer.source] : props.partial))
const evidence = computed(() => new Map((props.report?.evidence ?? props.answer?.evidence ?? []).map(item => [item.id, item])))
const findings = computed(() => props.report?.findings ?? props.answer?.findings ?? [])
const limitations = computed(() => props.report?.limitations ?? props.answer?.limitations ?? [])
const matching = { eligible: '符合已识别条件', ineligible: '不符合已识别条件', unknown: '信息不足' }
const findingGroups = [
  { id: 'derived_inference', label: '样本间的共性与差异' },
  { id: 'source_fact', label: '岗位条件与职责' },
  { id: 'learning_recommendation', label: '建议准备行动' },
] as const

function titleFor(id: string) {
  return samples.value.find(row => row.job_id === id)?.title ?? '岗位'
}

function references(ids: string[] = []) {
  return ids.map(id => evidence.value.get(id)).filter((item): item is ResearchEvidence => !!item)
}

function sourceReferences(ids: string[] = []) {
  return [...new Map(references(ids).map(item => [`${item.job_id}:${item.snapshot_id}`, item])).values()]
}
function excerpt(text: string) { return text.length > 220 ? text.slice(0, 220) + '…' : text }
function companyFor(id: string) { return samples.value.find(row => row.job_id === id)?.company || '岗位来源' }
</script>

<template>
  <article v-if="report || answer || partial.length" class="report" aria-label="研究结果">
    <header v-if="report || answer" class="report-summary">
      <h2>{{ report?.title || '岗位快答' }}</h2>
      <p v-if="report">{{ report.question }}</p>
      <p v-if="report && !report.decision" class="report-conclusion">{{ report.summary }}</p>
      <RouterLink v-if="report" class="job-link" :to="{ path: '/learn', query: { report: report.id } }">从报告生成学习计划</RouterLink>
      <div v-if="report" class="report-meta">
        <span>生成于 {{ formatJobDate(report.generated_at, true) }}</span>
        <span>{{ report.graph_version }}</span>
        <span v-if="report.model_id">使用模型 {{ report.model_id }}</span>
        <span v-if="report.matches.length">档案 v{{ report.profile_version }}</span>
      </div>
    </header>

    <ResearchDecisionView v-if="report?.decision" :report="report" :decision="report.decision" />

    <section v-if="report?.agent_collaboration" aria-label="Agent 协作记录">
      <h3>研究执行方式 · {{ { local: '本地研究', autonomous: '自主 Agent 协作', fallback: '已回退本地研究' }[report.agent_collaboration.mode] }}</h3>
      <p v-if="report.agent_collaboration.rounds">已完成 {{ report.agent_collaboration.rounds }} 轮团队调度。以下展示结论交流摘要。</p>
      <details v-if="report.agent_collaboration.messages?.length">
        <summary>查看 Agent 交流（{{ report.agent_collaboration.messages?.length }} 条）</summary>
        <ul class="citation-list">
          <li v-for="(item, index) in report.agent_collaboration.messages" :key="index">
            <strong>{{ item.sender }} → {{ item.recipient }}</strong>
            <p>{{ item.summary }}</p>
            <span v-if="item.evidence_ids?.length">引用：{{ item.evidence_ids.join('、') }}</span>
          </li>
        </ul>
      </details>
      <p v-for="(note, index) in report.agent_collaboration.limitations" :key="index">{{ note }}</p>
    </section>

    <section v-if="report?.web_sources?.length" aria-label="在线参考资料">
      <h3>在线参考资料</h3>
      <p>以下是本次检索或抓取的外部材料，招聘状态与要求请结合原始岗位证据核实。</p>
      <details v-for="item in report.web_sources" :key="item.id" class="evidence-disclosure">
        <summary>{{ item.title || item.url }}</summary>
        <p><a v-if="httpLink(item.url)" :href="httpLink(item.url)" target="_blank" rel="noopener noreferrer">查看来源 ↗</a> · 获取于 {{ formatJobDate(item.fetched_at, true) }}</p>
        <blockquote>{{ item.excerpt }}</blockquote>
        <small>引用 {{ item.id }}</small>
      </details>
    </section>

    <section v-if="report" aria-label="样本范围">
      <h3>样本范围</h3>
      <div class="report-meta">
        <span>{{ report.scope === 'public' ? '公开岗位' : '公开及已收录岗位' }}</span>
        <span v-if="report.requested_companies.length">企业 {{ report.requested_companies.join('、') }}</span>
        <span v-if="report.keyword">检索词 {{ report.keyword }}</span>
        <span v-if="report.city">城市 {{ report.city }}</span>
        <span>样本上限 {{ report.sample_limit }} 条</span>
      </div>
    </section>

    <section v-if="report?.skills.length && !report.decision" aria-label="样本技能统计">
      <h3>技能共性</h3>
      <div class="skill-table">
        <div v-for="item in report.skills" :key="item.skill" class="skill-row">
          <strong>{{ item.skill }}</strong>
          <progress :value="item.job_count" :max="report.sources.length" :aria-label="`${item.skill} 提及岗位数`" />
          <span>{{ item.job_count }} 个岗位 · {{ item.company_count }} 家企业</span>
        </div>
      </div>
    </section>

    <section v-for="group in findingGroups" v-show="!report?.decision && findings.some(item => item.kind === group.id)" :key="group.id" :aria-label="group.label">
      <h3>{{ group.label }}</h3>
      <article v-for="claim in findings.filter(item => item.kind === group.id)" :key="claim.key" class="claim">
        <p class="claim-text"><strong v-if="claim.kind === 'source_fact' && references(claim.evidence_ids)[0]">
          {{ titleFor(references(claim.evidence_ids)[0]!.job_id) }} · </strong>{{ excerpt(claim.text) }}</p>
        <div class="citation-chips" aria-label="结论来源">
          <RouterLink v-for="cite in sourceReferences(claim.evidence_ids)" :key="cite.snapshot_id" class="job-link"
            :to="{ path: '/jobs', query: { job: cite.job_id, snapshot: cite.snapshot_id } }">
            {{ companyFor(cite.job_id) }} · 快照 {{ cite.snapshot_id.slice(0, 8) }} ↗
          </RouterLink>
        </div>
        <details v-if="references(claim.evidence_ids).length || claim.text.length > 220" class="evidence-disclosure">
          <summary>查看完整结论与原文证据（{{ references(claim.evidence_ids).length }} 条）</summary>
          <p v-if="claim.text.length > 220" class="full-claim">{{ claim.text }}</p>
          <ul class="citation-list" aria-label="引用证据">
          <li v-for="cite in references(claim.evidence_ids)" :key="cite.id">
            <RouterLink class="job-link" :to="{ path: '/jobs', query: { job: cite.job_id, snapshot: cite.snapshot_id } }">
              {{ titleFor(cite.job_id) }} · 查看引用快照
            </RouterLink>
            <blockquote>{{ cite.excerpt }}</blockquote>
          </li>
          </ul>
        </details>
      </article>
    </section>

    <section v-if="report?.matches.length && !report.decision" aria-label="个人资格与技能差距">
      <h3>个人资格与技能差距</h3>
      <details v-for="item in report.matches" :key="item.job_id" class="claim">
        <summary>{{ titleFor(item.job_id) }} · {{ matching[item.eligibility] }}</summary>
        <ul class="citation-list">
          <li v-for="(condition, index) in item.conditions" :key="`${condition.field}-${index}`">
            {{ condition.label }} · {{ matching[condition.status] }}
            <blockquote v-if="condition.jd_excerpt">{{ condition.jd_excerpt }}</blockquote>
            <p v-if="condition.profile_evidence">档案记录 {{ condition.profile_evidence }}</p>
          </li>
        </ul>
        <p v-if="item.gaps.length">档案目前缺少这些技能的证据 {{ item.gaps.join('、') }}</p>
      </details>
    </section>

    <section v-if="samples.length" aria-label="来源与快照">
      <h3>{{ report || answer ? '来源与快照' : '已取得的岗位快照' }}</h3>
      <div class="table-scroll">
        <table>
          <thead><tr><th>企业与岗位</th><th>采集与核验</th><th>来源</th></tr></thead>
          <tbody><tr v-for="item in samples" :key="`${item.job_id}-${item.snapshot_id}`">
            <td><RouterLink class="job-link" :to="{ path: '/jobs', query: { job: item.job_id } }">{{ item.title }}</RouterLink>
              <small>{{ item.company || '企业未注明' }}<template v-if="item.location"> · {{ item.location }}</template></small>
              <JobActions v-if="report" :job-id="item.job_id" />
            </td>
            <td>{{ statusLabels[item.verification_status] }}<small>采集 {{ formatJobDate(item.captured_at, true) }}</small>
              <small v-if="item.last_verified_at">核验 {{ formatJobDate(item.last_verified_at, true) }}</small></td>
            <td><RouterLink class="job-link" :to="{ path: '/jobs', query: { job: item.job_id, snapshot: item.snapshot_id } }">第 {{ item.snapshot_version }} 版快照</RouterLink>
              <small v-if="httpLink(item.source_url)"><a class="job-link" :href="httpLink(item.source_url)" target="_blank" rel="noopener noreferrer">来源网页</a></small></td>
          </tr></tbody>
        </table>
      </div>
    </section>

    <section v-if="limitations.length" aria-label="研究限制">
      <h3>研究限制</h3>
      <ul class="limitations"><li v-for="note in limitations" :key="note">{{ note }}</li></ul>
    </section>
  </article>
</template>

<style scoped>
.report { display: grid; grid-template-columns: minmax(0, 1fr); gap: 14px; min-width: 0; }
.report h2, .report h3 { font-weight: 600; color: var(--ink); }
.report h3 { margin-bottom: 7px; }
.report-summary, .report section { border: 1px solid var(--border); border-radius: 4px; padding: 13px 14px; min-width: 0; overflow-wrap: anywhere; }
.report-summary p { margin-top: 6px; overflow-wrap: anywhere; }
.report-meta { display: flex; flex-wrap: wrap; gap: 8px 14px; color: var(--secondary); font-size: 12px; margin-top: 4px; }
.skill-row { display: grid; grid-template-columns: minmax(80px, 1fr) minmax(55px, 2fr) minmax(100px, 1fr); gap: 10px; align-items: center; padding: 5px 0; }
.skill-row progress { width: 100%; height: 7px; accent-color: var(--brand); }
.claim { padding: 7px 0; border-top: 1px solid var(--border); overflow-wrap: anywhere; }
.claim summary { cursor: pointer; }
.citation-list { padding: 7px 0 1px 16px; color: var(--secondary); }
.citation-list blockquote { padding: 5px 8px; margin: 4px 0; background: var(--subtle); }
.limitations { list-style: disc; padding-inline-start: 18px; color: var(--secondary); }
.table-scroll { overflow-x: auto; }
.table-scroll table { border-collapse: collapse; width: 100%; min-width: 465px; }
.table-scroll th { background: var(--subtle); font-weight: 600; }
.table-scroll td, .table-scroll th { padding: 7px 8px; border-bottom: 1px solid var(--border); text-align: left; vertical-align: top; }
.table-scroll small { display: block; color: var(--secondary); }
.report { gap: 16px; line-height: 1.65; }
.report-summary, .report section { border-radius: 16px; padding: 16px; background: white; }
.report-summary { border: 0; padding: 0 0 24px; border-bottom: 1px solid var(--border); border-radius: 0; }
.report-summary h2 { font-size: 19px; line-height: 1.5; }
.report-summary > p:first-of-type { color: #7b879a; font-size: 13px; }
.report-conclusion { padding: 14px 16px; background: #f6f8fc; border: 1px solid var(--border); border-radius: 14px; margin-block: 14px !important; color: #33445e; font-size: 13px; }
.report h3 { font-size: 15px; margin-bottom: 10px; }
.claim { margin-block: 12px; padding: 12px 14px; border: 1px solid var(--border); border-radius: 12px; }
.claim summary { font-size: 13px; color: #283a54; line-height: 1.65; }
.citation-list { padding-inline-start: 0; font-size: 12px; }
.citation-list li { margin-top: 12px; }
.citation-list blockquote { border-left: 3px solid #d6e3fa; border-radius: 0 8px 8px 0; padding: 10px 14px; }
.report-meta { gap: 8px; margin-top: 10px; }
.report-meta span { background: #f1f5fb; padding: 4px 9px; border-radius: 6px; }
.skill-row { padding-block: 7px; }
.claim-text { color: #283a54; line-height: 1.65; }
.citation-chips { display: flex; flex-wrap: wrap; gap: 7px; margin-top: 10px; }
.citation-chips a { padding: 3px 9px; border-radius: 6px; background: #f1f5fb; color: #647996; font-size: 11px; }
.evidence-disclosure { margin-top: 10px; font-size: 12px; color: #71819a; }
.full-claim { white-space: pre-wrap; margin-top: 12px; color: #4a5e78; }
.skill-row progress { border: 0; background: #eaf0f8; border-radius: 6px; overflow: hidden; }
.skill-row progress::-webkit-progress-bar { background: #eaf0f8; border-radius: 6px; }
.skill-row progress::-webkit-progress-value { background: var(--brand); border-radius: 6px; }
.skill-row progress::-moz-progress-bar { background: var(--brand); border-radius: 6px; }
@media (max-width: 600px) { .report-summary, .report section { padding: 16px; } .claim { padding: 12px; } .skill-row { grid-template-columns: 1fr 1fr; } .skill-row span { grid-column: 1/-1; } }
</style>
