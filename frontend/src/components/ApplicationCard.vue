<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { updateApplication, stageLabels, type Application, type Stage } from '../api/jobActions'
import { formatJobDate } from './jobPresentation'

const props = defineProps<{ item: Application; csrf: string }>()
const emit = defineEmits<{ updated: [item: Application]; open: [id: string] }>()
const notes = ref(props.item.notes)
const stage = ref<Stage>(props.item.stage)
const busy = ref(false)
const error = ref('')
const title = computed(() => props.item.job?.title || props.item.manual_job_title || '关联岗位当前不可见')
const recordedStages = computed(() => Object.entries(props.item.stage_notes ?? {})
  .filter(([, note]) => Object.values(note).some(value => value?.trim())).map(([key]) => stageLabels[key as Stage]))
watch(() => props.item, item => { notes.value = item.notes; stage.value = item.stage })

async function save(archive = false) {
  if (busy.value) return false
  busy.value = true
  error.value = ''
  try {
    const updated = await updateApplication(props.item.id, {
      expected_version: props.item.version, notes: notes.value, stage: stage.value,
      ...(archive ? { is_archived: true } : {}),
    }, props.csrf)
    emit('updated', updated)
    return true
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '保存失败，请重试。'
    return false
  } finally { busy.value = false }
}

async function open() {
  if (notes.value !== props.item.notes && !await save()) return
  emit('open', props.item.id)
}
</script>

<template>
  <article class="application-card" :aria-label="title">
    <button type="button" class="card-title" @click="open">{{ title }}</button>
    <p class="company">{{ item.job?.company || item.manual_company_name || '—' }}</p>
    <label class="sr-only" :for="`notes-${item.id}`">投递备注 {{ title }}</label>
    <textarea :id="`notes-${item.id}`" v-model="notes" rows="2" maxlength="3000" placeholder="添加投递备注" :disabled="busy" />
    <div class="card-controls">
      <select v-model="stage" :aria-label="`投递阶段 ${title}`" :disabled="busy" @change="save()">
        <option v-for="(label, key) in stageLabels" :key="key" :value="key">{{ label }}</option>
      </select>
      <button type="button" class="job-link" :disabled="busy || notes === item.notes" @click="save()">保存备注</button>
    </div>
    <p v-if="recordedStages.length" class="recorded">已记录 {{ recordedStages.join('、') }}</p>
    <div class="card-controls">
      <button type="button" class="job-link" :disabled="busy" @click="open">阶段备注与复盘</button>
      <button type="button" class="archive" :disabled="busy" @click="save(true)">归档</button>
    </div>
    <small v-if="item.next_action_at">下次跟进 {{ formatJobDate(item.next_action_at, true) }}</small>
    <p v-if="error" role="alert" class="account-error">{{ error }}</p>
  </article>
</template>

<style scoped>
.application-card { display: grid; gap: 9px; padding: 13px; border: 1px solid var(--border); border-radius: 4px; background: var(--surface); min-width: 0; }
.card-title { font-weight: 650; text-align: start; overflow-wrap: anywhere; }
.card-title:hover { color: var(--brand); }
.company, small, .recorded { color: var(--secondary); font-size: 12px; }
.card-controls { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 6px; }
textarea, select { padding: 6px 8px; border: 1px solid var(--border); border-radius: 4px; background: var(--surface); color: var(--ink); min-width: 0; max-width: 100%; }
textarea { width: 100%; resize: vertical; }
select { max-width: 120px; font-size: 12px; }
.archive { color: var(--secondary); font-size: 12px; }
.job-link:disabled { opacity: .5; cursor: default; }
</style>
