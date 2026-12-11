<script setup lang="ts">
import type { components } from '../api/schema'
defineProps<{ value?: components['schemas']['RecommendationScore'] | null }>()
</script>
<template>
  <section v-if="value" class="recommendation-panel" aria-label="推荐指数评估">
    <header><div><p class="eyebrow">RECOMMENDATION · 可解释评估</p><h3>综合推荐指数</h3></div>
      <strong>{{ value.score ?? '—' }}<small> / 100</small></strong></header>
    <p v-if="value.version === 'itemcf-hybrid-v1'" class="recommendation-note">{{ { hybrid: '内容与 ItemCF 混合推荐', itemcf: 'ItemCF 协同推荐', content: '内容与偏好推荐', quality: '来源与时效推荐' }[value.mode ?? 'quality'] }} · {{ value.version }}</p>
    <div class="recommendation-dimensions">
      <div v-for="dimension in value.dimensions" :key="dimension.key" class="recommendation-dimension">
        <div><span>{{ dimension.label }}</span><b>{{ dimension.score ?? '待补充' }}<small v-if="dimension.score != null"> 分</small></b></div>
        <progress v-if="dimension.score != null" :value="dimension.score" max="100" :aria-label="dimension.label" />
        <p>权重 {{ dimension.weight }}% · {{ dimension.explanation }}</p>
      </div>
    </div>
    <p class="recommendation-note">已知维度权重覆盖 {{ value.available_weight }}%；仅用有依据的维度加权，不是录用概率。薪资不跨币种或计薪周期比较。</p>
    <p v-for="reason in value.reasons" :key="reason" class="recommendation-note">{{ reason }}</p>
  </section>
</template>
<style scoped>
.recommendation-panel { padding: 14px; border: 1px solid #dce6f8; border-radius: 16px; background: #f8faff; }
header, .recommendation-dimension > div { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
header { margin-bottom: 12px; }
h3 { font-weight: 650; font-size: 16px; }
header > strong { font-size: 24px; color: var(--brand); white-space: nowrap; }
small { font-size: 12px; font-weight: 400; color: #718096; }
.recommendation-dimensions { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.recommendation-dimension { padding: 10px; background: white; border: 1px solid var(--border); border-radius: 12px; }
.recommendation-dimension > div { font-size: 12px; }
.recommendation-dimension b { color: var(--brand); white-space: nowrap; }
progress { width: 100%; height: 5px; margin-top: 7px; accent-color: var(--brand); }
progress { border: 0; background: #eaf0f8; border-radius: 6px; overflow: hidden; }
progress::-webkit-progress-bar { background: #eaf0f8; border-radius: 6px; }
progress::-webkit-progress-value { background: var(--brand); border-radius: 6px; }
progress::-moz-progress-bar { background: var(--brand); border-radius: 6px; }
.recommendation-dimension p, .recommendation-note { color: #758298; font-size: 11px; line-height: 1.6; margin-top: 7px; }
@media (max-width: 550px) { .recommendation-dimensions { grid-template-columns: 1fr; } .recommendation-panel { padding: 16px; } }
</style>
