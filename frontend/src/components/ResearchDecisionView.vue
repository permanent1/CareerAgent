<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import type { ResearchReport } from '../api/research'
import { formatJobDate } from './jobPresentation'

const props = defineProps<{ report: ResearchReport; decision: NonNullable<ResearchReport['decision']> }>()
const labels = { apply_now: '优先查看投递', prepare_first: '先补充证据', verify_first: '先核实条件', deprioritize: '暂缓投入', compare_only: '岗位对比' }
const categories: Record<string, string> = { campus: '应届生正式岗', daily_internship: '日常实习', conversion_internship: '转正实习' }
const degrees: Record<string, string> = { associate: '大专', bachelor: '本科', master: '硕士', doctorate: '博士', unrestricted: '不限' }
const conditions = { eligible: '符合已识别条件', ineligible: '存在资格冲突', unknown: '信息不足' }
const stats = computed(() => [
  { label: '纳入岗位', value: props.decision.jobs.length },
  { label: '优先查看', value: props.decision.jobs.filter(j => j.recommendation === 'apply_now').length },
  { label: '待核实', value: props.decision.jobs.filter(j => j.recommendation === 'verify_first').length },
  { label: '准备行动', value: props.decision.actions.length },
])
function source(id: string) { return props.report.sources.find(s => s.job_id === id) }
function cited(ids: string[]) {
  const refs = props.report.evidence.filter(e => ids.includes(e.id))
  return [...new Map(refs.map(e => [e.snapshot_id, e])).values()]
}
</script>

<template>
  <div class="decision-content" :class="`focus-${decision.focus}`">
    <section class="answer-panel" aria-label="决策结论">
      <div class="section-title"><h3>先看结论</h3><span class="mode-badge">{{ decision.synthesis_mode === 'model' ? 'AI 分析 + 本地条件对照' : decision.synthesis_mode === 'fallback' ? 'AI 暂不可用 · 本地对照' : '本地条件对照' }}</span></div>
      <p class="lead">{{ decision.summary }}</p>
      <p v-if="!decision.profile_used" class="muted">勾选“结合我的档案”重新研究，可获得个人资格对照与简历证据缺口。</p>
      <div class="decision-stats"><div v-for="stat in stats" :key="stat.label"><strong>{{ stat.value }}</strong><span>{{ stat.label }}</span></div></div>
      <div v-if="decision.narrative" class="ai-answer">
        <h4>针对本次问题的分析 <small>AI 推断，请结合原文判断</small></h4>
        <p>{{ decision.narrative.answer.text }}</p>
        <div class="refs"><RouterLink v-for="e in cited(decision.narrative.answer.evidence_ids)" :key="e.id" :to="{ path: '/jobs', query: { job: e.job_id, snapshot: e.snapshot_id } }">{{ source(e.job_id)?.company }} · 原文 ↗</RouterLink></div>
        <ul class="tradeoffs"><li v-for="(note, index) in decision.narrative.tradeoffs" :key="index"><p>{{ note.text }}</p><div class="refs"><RouterLink v-for="e in cited(note.evidence_ids)" :key="e.id" :to="{ path: '/jobs', query: { job: e.job_id, snapshot: e.snapshot_id } }">{{ source(e.job_id)?.company }} · 依据 ↗</RouterLink></div></li></ul>
      </div>
    </section>

    <section class="comparison-panel" aria-label="逐岗位决策对照">
      <h3>{{ decision.profile_used ? '逐岗位决策：先投什么，为什么' : '逐岗位对比：要求与取舍' }}</h3>
      <p class="muted">条件对照来自所引快照；“缺少证据”表示档案未体现，不代表不会。薪资和截止时间只展示来源已披露的信息。</p>
      <article v-for="job in decision.jobs" :key="job.job_id" class="decision-job">
        <div class="job-heading"><div><small>{{ source(job.job_id)?.company }} · {{ source(job.job_id)?.location || '城市待确认' }}</small><RouterLink :to="{ path: '/jobs', query: { job: job.job_id, snapshot: job.snapshot_id } }">{{ source(job.job_id)?.title }}</RouterLink></div><span class="recommendation" :class="job.recommendation">{{ labels[job.recommendation] }}</span></div>
        <p>{{ job.rationale }}</p>
        <ul v-if="job.requirement_notes?.length" class="requirement-notes"><li v-for="note in job.requirement_notes" :key="note">{{ note }}</li></ul>
        <dl class="job-facts"><div><dt>招聘类别</dt><dd>{{ categories[job.recruitment_category || ''] || '需核对类别' }}</dd></div><div><dt>学历 / 届别</dt><dd>{{ degrees[job.degree || ''] || job.degree || '未披露' }} / {{ job.graduation_year ? `${job.graduation_year}届（核对完整范围）` : '未披露' }}</dd></div><div><dt>薪资 / 截止</dt><dd>{{ job.salary || '薪资未披露' }} / {{ job.deadline_at ? formatJobDate(job.deadline_at) : '截止时间未披露' }}</dd></div></dl>
        <div class="evidence-columns"><div><h4>JD 提及技能</h4><p>{{ job.mentioned_skills.join('、') || '未识别到技术标签，请阅读原文' }}</p><template v-if="decision.profile_used"><h4>档案已有证据</h4><p>{{ job.supported_skills.join('、') || '暂无可用于本次对照的技能证据' }}</p></template></div><div><template v-if="decision.profile_used"><h4>档案待补充证据</h4><p>{{ job.missing_evidence.join('、') || '未识别到证据缺口，不等于覆盖完整要求' }}</p></template><h4>投递前要核实</h4><ul><li v-for="note in [...job.blockers, ...job.questions]" :key="note">{{ note }}</li></ul><p v-if="!job.blockers.length && !job.questions.length">仍需阅读官网完整要求与当前批次。</p></div></div>
        <details v-if="report.matches.find(m => m.job_id === job.job_id)" class="condition-details"><summary>查看资格判断的原文与档案依据</summary><div v-for="(check, index) in report.matches.find(m => m.job_id === job.job_id)?.conditions" :key="index"><strong>{{ check.label }} · {{ conditions[check.status] }}</strong><p>JD：{{ check.jd_excerpt || '暂无明确依据' }}</p><p>档案：{{ check.profile_evidence || '未提供' }}</p></div></details>
        <details v-if="job.evidence_ids.length" class="condition-details"><summary>查看岗位原文证据</summary><blockquote v-for="e in report.evidence.filter(e => job.evidence_ids.includes(e.id))" :key="e.id">{{ e.excerpt }}</blockquote></details>
      </article>
    </section>

    <section v-if="decision.skill_priorities.length" class="skills-panel" aria-label="准备优先级">
      <h3>优先准备什么</h3><p class="muted">按本次样本的证据缺口与岗位覆盖数排序，覆盖数不等于市场需求或录用概率。</p>
      <div class="skill-priorities"><div v-for="skill in decision.skill_priorities" :key="skill.skill"><strong>{{ skill.skill }}</strong><span>覆盖 {{ skill.job_count }} 个岗位</span><span>{{ skill.missing_evidence_count == null ? '未做个人缺口判断' : skill.missing_evidence_count ? `${skill.missing_evidence_count} 个未见资格冲突的岗位缺少相关证据` : '未识别到新增证据缺口' }}</span></div></div>
    </section>

    <section class="actions-panel" aria-label="可执行准备清单">
      <h3>接下来怎么做</h3><p class="muted">时间是建议顺序，按个人基础调整；每项行动都有明确产出，已有合格作品可直接整理证据。</p>
      <article v-for="(action, index) in decision.actions" :key="index" class="action-card"><div class="section-title"><h4><span class="priority">{{ action.priority }}</span>{{ action.title }}</h4><small>{{ action.when }}</small></div><p>{{ action.task }}</p><dl><div><dt>要交付</dt><dd>{{ action.deliverable }}</dd></div><div><dt>完成标准</dt><dd>{{ action.done_when }}</dd></div></dl><div class="refs"><RouterLink v-for="id in action.job_ids" :key="id" :to="{ path: '/jobs', query: { job: id, snapshot: source(id)?.snapshot_id } }">{{ source(id)?.company }} · {{ source(id)?.title }} ↗</RouterLink></div></article>
      <p v-if="!decision.actions.length" class="muted">当前可引用证据不足，先查看岗位原文并补齐档案，再生成准备建议。</p>
    </section>
  </div>
</template>

<style scoped>
.decision-content { display:flex; flex-direction:column; gap:14px; font-size:13px; line-height:1.6; min-width:0; }
section { border:1px solid var(--border); border-radius:12px; padding:16px; background:white; min-width:0; }
h3 { font-size:15px; font-weight:600; color:var(--ink); margin-bottom:8px; } h4 { font-weight:600; color:var(--ink); }
.muted, small, dt { color:var(--secondary); font-size:12px; }.muted { margin:5px 0 12px; }
.section-title, .job-heading { display:flex; justify-content:space-between; align-items:flex-start; flex-wrap:wrap; gap:8px; }
.mode-badge { padding:3px 8px; border-radius:5px; background:#eef4ff; color:#416490; font-size:11px; }
.lead { color:#263d5a; }.decision-stats { display:grid; grid-template-columns:repeat(4,1fr); gap:8px; margin-top:14px; }
.decision-stats > div { background:#f6f8fc; padding:9px 12px; border-radius:8px; display:flex; flex-direction:column; }.decision-stats strong { font-size:21px; font-weight:600; }.decision-stats span { font-size:12px; color:var(--secondary); }
.ai-answer { margin-top:16px; padding-top:14px; border-top:1px solid var(--border); }.ai-answer p { margin-top:7px; white-space:pre-wrap; }.ai-answer small { font-weight:400; }
.tradeoffs { margin-top:10px; padding-left:17px; list-style:disc; }.tradeoffs li { margin-top:10px; }
.decision-job { padding:14px 0; border-top:1px solid var(--border); }.decision-job:last-child { padding-bottom:0; }.job-heading a { display:block; color:var(--brand); font-weight:600; }.decision-job > p { margin:8px 0; color:#475c77; }
.recommendation { padding:3px 8px; font-size:11px; border-radius:5px; background:#edf2f9; color:#51637e; white-space:nowrap; }.apply_now { background:#e8f8f1; color:#007e62; }.verify_first, .prepare_first { background:#fff6e4; color:#956300; }.deprioritize { background:#fff0f0; color:#a54545; }
.requirement-notes { padding:8px 12px; margin:8px 0; border-radius:7px; background:#f3f7ff; color:#4e6484; font-size:12px; list-style:disc; list-style-position:inside; }
.job-facts { display:grid; grid-template-columns:1fr 1fr 1.4fr; gap:10px; background:#f8fafc; border-radius:8px; padding:10px; }.job-facts dd { margin-top:2px; }
.evidence-columns { display:grid; grid-template-columns:1fr 1fr; gap:18px; margin:12px 0; }.evidence-columns h4 { font-size:12px; margin:6px 0 3px; }.evidence-columns ul { padding-left:16px; list-style:disc; }.evidence-columns li { margin:3px 0; }
.condition-details { margin-top:9px; font-size:12px; color:#5e718c; }.condition-details summary { cursor:pointer; }.condition-details > div { padding:8px; margin-top:7px; background:#f7f9fc; border-radius:6px; }.condition-details blockquote { border-left:2px solid #d5e2f8; padding:7px 10px; margin-top:8px; white-space:pre-wrap; overflow-wrap:anywhere; }
.skill-priorities { display:grid; grid-template-columns:1fr 1fr; gap:8px; }.skill-priorities > div { display:flex; flex-wrap:wrap; gap:5px 10px; border:1px solid var(--border); border-radius:7px; padding:9px; }.skill-priorities span { font-size:12px; color:var(--secondary); }.skill-priorities span:last-child { flex-basis:100%; }
.action-card { padding:12px; border:1px solid var(--border); border-radius:9px; margin-top:10px; }.action-card > p { margin:8px 0; }.action-card dl > div { display:grid; grid-template-columns:66px 1fr; gap:8px; margin-top:5px; }.priority { background:#eef4ff; color:var(--brand); padding:2px 5px; font-size:11px; border-radius:4px; margin-right:7px; }
.refs { display:flex; flex-wrap:wrap; gap:6px; margin-top:8px; }.refs a { font-size:11px; color:var(--brand); background:#f1f5fb; padding:3px 7px; border-radius:5px; overflow-wrap:anywhere; }
.focus-skill_gap .skills-panel { order:1; }.focus-skill_gap .actions-panel { order:2; }.focus-skill_gap .comparison-panel { order:3; }
@media (max-width:650px) { section { padding:12px; }.job-facts, .evidence-columns, .skill-priorities { grid-template-columns:1fr; gap:7px; }.decision-stats { grid-template-columns:repeat(2,1fr); }.section-title small { display:block; } }
</style>
