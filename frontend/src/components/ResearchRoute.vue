<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { ResearchEvent, ResearchRun, ResearchStage } from '../api/research'
import { formatJobDate } from './jobPresentation'

const props = defineProps<{ events: ResearchEvent[]; run?: ResearchRun }>()
const steps = [
  { id: 'queue', label: '异步入队', technical: 'API · Scheduler · Worker', input: '研究范围与会话权限', output: '持久任务编号和队列投递' },
  { id: 'context', label: '授权与上下文', technical: 'ContextAssembler', input: '指定岗位、企业和本次档案授权', output: '可用数据范围、查询条件' },
  { id: 'plan', label: '任务规划', technical: 'Planner · PlanValidator', input: '研究目标、工具白名单和预算', output: '通过依赖和无环检查的任务计划' },
  { id: 'discovery', label: '调度与检索', technical: 'Orchestrator · Discovery', input: '就绪任务与授权岗位范围', output: '归档岗位快照的索引' },
  { id: 'analysis', label: '分析与匹配', technical: 'Analysis · Matching', input: '岗位快照与本次授权档案', output: '技能提及、资格三态和差距' },
  { id: 'observer', label: '证据核查', technical: 'Observer', input: '候选发现、原文引用与招聘状态', output: '证据缺口、限定范围补查决定' },
  { id: 'report', label: '生成报告', technical: 'Synthesis · FinalValidator', input: '已核查材料与限制说明', output: '带精确快照引用的持久报告' },
] as const

const active = ref<ResearchStage>()
const selected = computed(() => steps.find(step => step.id === active.value))
const stageEvents = computed(() => props.events.filter(item => item.stage === active.value))
watch(() => props.run?.run_id, () => { active.value = undefined })

function state(id: ResearchStage) {
  const history = props.events.filter(event => event.stage === id)
  if (id === 'queue' && history.some(event => event.type === 'run_started' || event.type === 'run_resumed')) return 'done'
  if (id === 'report' && props.run?.status === 'succeeded') return 'done'
  const latest = new Map(history.map(event => [event.task_id, event.type]))
  const values = [...latest.values()]
  if (values.some(value => value === 'task_failed' || value === 'task_cancelled')) return 'paused'
  if (values.some(value => value === 'task_started' || value === 'run_queued')) {
    return props.run?.finished_at ? 'paused' : 'running'
  }
  if (values.includes('task_completed')) return id === 'report' && props.run?.status !== 'running' ? 'paused' : 'done'
  return 'waiting'
}
const labels = { done: '已完成', paused: '已中止', running: '进行中', waiting: '待执行' }
</script>

<template>
  <section class="console-panel route-panel" aria-labelledby="research-route-heading">
    <h2 id="research-route-heading" class="panel-header">Agent 执行路线</h2>
    <div class="route-scroll" aria-label="研究执行阶段" tabindex="0">
      <div class="route-cards">
        <button v-for="step in steps" :key="step.id" type="button" class="route-node"
          :data-state="state(step.id)" :aria-expanded="active === step.id"
          @click="active = active === step.id ? undefined : step.id">
          <span>{{ step.label }}</span>
          <small>{{ step.technical }}</small>
          <span class="route-status">{{ labels[state(step.id)] }}</span>
        </button>
      </div>
    </div>
    <div v-if="selected" class="route-detail">
      <dl><div><dt>输入</dt><dd>{{ selected.input }}</dd></div><div><dt>产物</dt><dd>{{ selected.output }}</dd></div></dl>
      <ul v-if="stageEvents.length">
        <li v-for="item in stageEvents" :key="item.seq">
          <time :datetime="item.timestamp">{{ formatJobDate(item.timestamp, true) }}</time>
          {{ item.message }} <span v-if="item.count != null" class="route-count">{{ item.count }} 项</span>
        </li>
      </ul>
    </div>
  </section>
</template>

<style scoped>
.route-panel { min-width: 0; }
.route-scroll { padding: 12px 14px; overflow-x: auto; }
.route-cards { display: grid; grid-template-columns: repeat(7, minmax(115px, 1fr)); gap: 8px; }
.route-node { display: grid; gap: 4px; min-width: 0; text-align: left; padding: 8px 10px; border: 1px solid var(--border); border-radius: 4px; background: var(--subtle); }
.route-node[aria-expanded='true'], .route-node[data-state='running'] { border-color: var(--brand); background: #eef5ff; }
.route-node span:first-child { font-weight: 600; }
.route-node small, .route-status, .route-detail time { color: var(--secondary); font-size: 11px; }
.route-node[data-state='done'] .route-status { color: #136d47; }
.route-node[data-state='paused'] .route-status { color: var(--danger); }
.route-detail { padding: 0 14px 12px; font-size: 13px; }
.route-detail dl { display: flex; flex-wrap: wrap; gap: 12px; }
.route-detail dl div { display: flex; gap: 8px; }
.route-detail dt { font-weight: 600; }
.route-detail dd, .route-detail li { color: var(--secondary); }
.route-detail ul { margin-top: 8px; padding-left: 16px; list-style: disc; }
.route-count { padding-inline-start: 4px; }
.route-scroll { padding: 14px 16px; }
.route-cards { gap: 8px; }
.route-node { padding: 10px; border-radius: 10px; background: #f8faff; gap: 5px; }
.route-detail { padding: 0 16px 14px; line-height: 1.6; }
</style>
