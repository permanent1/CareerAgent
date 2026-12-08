<script setup lang="ts">
import { CircleAlert, CircleCheck, LoaderCircle, ShieldCheck } from 'lucide-vue-next'
import { NButton } from 'naive-ui'
import { onMounted, onUnmounted, ref } from 'vue'
import { getServiceStatus } from '../api/client'

defineProps<{ showJobSources?: boolean }>()
const status = ref<'loading' | 'ready' | 'error'>('loading')
let request: AbortController | undefined

async function refresh() {
  request?.abort()
  const controller = new AbortController()
  request = controller
  status.value = 'loading'
  const timeout = setTimeout(() => controller.abort(), 5_000)

  try {
    await getServiceStatus(undefined, controller.signal)
    if (request === controller) status.value = 'ready'
  } catch {
    if (request === controller) status.value = 'error'
  } finally {
    clearTimeout(timeout)
    if (request === controller) request = undefined
  }
}

onMounted(refresh)
onUnmounted(() => {
  const controller = request
  request = undefined
  controller?.abort()
})
</script>

<template>
  <div class="service-strip">
    <div class="shell flex flex-wrap items-center gap-x-3 gap-y-1 py-1.5">
      <div role="status" class="flex min-h-6 items-center gap-2 text-xs">
        <template v-if="status === 'loading'">
          <LoaderCircle :size="14" class="animate-spin motion-reduce:animate-none" aria-hidden="true" />
          正在连接 API
        </template>
        <template v-else-if="status === 'ready'">
          <CircleCheck :size="14" class="text-[var(--success)]" aria-hidden="true" />
          API 已连接
        </template>
        <template v-else>
          <CircleAlert :size="14" class="text-[var(--danger)]" aria-hidden="true" />
          API 连接失败
        </template>
      </div>
      <NButton v-if="status === 'error'" size="tiny" @click="refresh">重试连接</NButton>
      <p v-if="showJobSources && status === 'ready'" class="ml-auto flex items-center gap-1.5 text-xs">
        <ShieldCheck :size="14" class="text-[var(--brand)]" aria-hidden="true" /> JD 原文、匹配解释与学习建议分开展示
      </p>
    </div>
  </div>
</template>
