<script setup lang="ts">
import { Background, Controls, Position, VueFlow, type Edge, type Node } from '@xyflow/vue'
import '@xyflow/vue/style.css'
import { computed, ref } from 'vue'
import type { SkillGraph, SkillNode } from '../api/learning'

const props = defineProps<{ graph: SkillGraph; selected?: string }>()
const emit = defineEmits<{ select: [id: string] }>()
const mode = ref<'flow' | 'list'>('flow')
const origins: Record<SkillNode['origin'], string> = {
  required: 'JD 明确要求', preferred: 'JD 加分项', mentioned: 'JD 提及', prerequisite: '建议先修', recommended: '方向推荐',
}

const layout = computed(() => {
  const levels = new Map<string, number>()
  const columns: number[] = []
  const levelsOf = (node: SkillNode) => node.prerequisites.reduce((max, id) => Math.max(max, (levels.get(id) ?? -1) + 1), 0)
  const nodes: Node[] = []
  const edges: Edge[] = []
  for (const item of props.graph.nodes) {
    const level = levelsOf(item)
    levels.set(item.id, level)
    const line = columns[level] ?? 0
    columns[level] = line + 1
    nodes.push({ id: item.id, position: { x: level * 215, y: line * 79 }, data: { label: `${item.name} · ${origins[item.origin]}` },
      sourcePosition: Position.Right, targetPosition: Position.Left, class: `origin-${item.origin}`, selected: props.selected === item.id })
    for (const parent of item.prerequisites) {
      edges.push({ id: `${parent}-${item.id}`, source: parent, target: item.id, type: 'smoothstep' })
    }
  }
  return { nodes, edges }
})
</script>

<template>
  <div class="graph-contents">
    <p v-if="!graph.nodes.length" role="status">所选岗位暂无已收录的技能。可查看资格原文或选择一个学习方向。</p>
    <template v-else>
      <div class="graph-tools">
        <div class="graph-legend" aria-label="技能来源图例"><span v-for="(label, key) in origins" :key="key" class="origin-label" :class="`origin-${key}`">{{ label }}</span></div>
        <div class="graph-toggle"><button class="job-control" type="button" :aria-pressed="mode === 'flow'" @click="mode = 'flow'">图谱</button>
          <button class="job-control" type="button" :aria-pressed="mode === 'list'" @click="mode = 'list'">文本列表</button></div>
      </div>
      <div v-if="mode === 'flow'" class="flow-view" aria-label="技能依赖图">
        <VueFlow :key="graph.dictionary_version + layout.nodes.map(item => item.id).join()" :nodes="layout.nodes" :edges="layout.edges"
          fit-view :fit-view-options="{ padding: 0.25, maxZoom: 1.1 }" :nodes-draggable="false" :nodes-connectable="false"
          :delete-key-code="null" :zoom-on-scroll="false" @node-click="event => emit('select', event.node.id)">
          <Background :gap="16" pattern-color="#d2def0" />
          <Controls :show-interactive="false" />
        </VueFlow>
      </div>
      <ol class="skill-list" :class="{ 'mobile-list': mode === 'flow' }" aria-label="有序技能列表">
        <li v-for="item in graph.nodes" :key="item.id">
          <button type="button" class="job-link" :aria-pressed="selected === item.id" @click="emit('select', item.id)">{{ item.name }}</button>
          <span class="origin-label" :class="`origin-${item.origin}`">{{ origins[item.origin] }}</span>
          <small v-if="item.prerequisites.length">先修 {{ item.prerequisites.map(key => graph.nodes.find(other => other.id === key)?.name).filter(Boolean).join('、') }}</small>
        </li>
      </ol>
    </template>
  </div>
</template>

<style scoped>
.graph-contents { min-width: 0; display: grid; gap: 10px; }
.graph-tools, .graph-legend, .graph-toggle { display: flex; flex-wrap: wrap; align-items: center; gap: 7px; }
.graph-tools { justify-content: space-between; }
.graph-toggle button[aria-pressed='true'] { color: var(--brand); border-color: var(--brand); }
.flow-view { height: 305px; min-width: 0; background: #f8fbff; border: 1px solid var(--border); border-radius: 4px; }
.flow-view :deep(.vue-flow__node) { border-radius: 6px; border-width: 1px; width: 177px; font-size: 12px; }
.origin-label { display: inline-flex; padding: 2px 7px; border-radius: 4px; font-size: 12px; border: 1px solid var(--border); }
.origin-required, .flow-view :deep(.origin-required) { background: #eaf3ff; color: #154d9d; border-color: #aac8fb; }
.origin-preferred, .flow-view :deep(.origin-preferred) { background: #e6f7ee; color: #126643; border-color: #b5e6cd; }
.origin-prerequisite, .flow-view :deep(.origin-prerequisite) { background: #fff4df; color: #805200; border-color: #ead4a8; }
.origin-mentioned, .origin-recommended { background: #f3f5f9; color: var(--secondary); }
.skill-list { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 240px), 1fr)); gap: 8px; }
.skill-list.mobile-list { display: none; }
.skill-list li { display: flex; flex-wrap: wrap; align-items: center; gap: 7px; padding: 8px; border: 1px solid var(--border); border-radius: 4px; }
.skill-list small { width: 100%; color: var(--secondary); }
.skill-list button[aria-pressed='true'] { font-weight: 700; }
@media (max-width: 767px) { .graph-toggle, .flow-view { display: none; } .skill-list.mobile-list { display: grid; } }
</style>
