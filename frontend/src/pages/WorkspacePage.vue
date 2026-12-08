<script setup lang="ts">
import { Inbox, LockKeyhole, SearchX } from 'lucide-vue-next'
import { NEmpty } from 'naive-ui'
import type { Component } from 'vue'
import { RouterLink } from 'vue-router'

defineProps<{
  label: string
  state: 'empty' | 'unauthorized' | 'not-found'
  title: string
  description?: string
}>()

const icons: Record<'empty' | 'unauthorized' | 'not-found', Component> = {
  empty: Inbox,
  unauthorized: LockKeyhole,
  'not-found': SearchX,
}
</script>

<template>
  <section class="console-panel" aria-labelledby="workspace-title">
    <h1 id="workspace-title" class="panel-header">{{ label }}</h1>
    <NEmpty :show-description="false" class="workspace-state">
      <template #icon><component :is="icons[state]" :size="24" aria-hidden="true" /></template>
      <template #extra>
        <div class="flex flex-col items-center gap-2">
          <h2 class="font-semibold text-[var(--ink)]">{{ title }}</h2>
          <p v-if="description" class="max-w-md text-center text-[var(--secondary)]">
            {{ description }}
          </p>
          <RouterLink v-if="state === 'not-found'" to="/jobs" class="text-[var(--brand)]">
            返回岗位广场
          </RouterLink>
        </div>
      </template>
    </NEmpty>
  </section>
</template>
