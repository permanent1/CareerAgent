<script setup lang="ts">
import { ref, watch } from 'vue'
import { X } from 'lucide-vue-next'
import { dismissToast, toasts } from '../stores/toasts'
const panel = ref<HTMLElement>()
watch(() => toasts.value.length, count => {
  if (count) panel.value?.showPopover?.()
  else panel.value?.hidePopover?.()
}, { flush: 'post' })
</script>

<template>
  <aside ref="panel" popover="manual" class="toast-stack" aria-label="操作提示" aria-live="polite" aria-relevant="additions">
    <div v-for="item in toasts" :key="item.id" class="toast-message" :data-kind="item.kind" :role="item.kind === 'error' ? 'alert' : 'status'">
      <span class="toast-dot" aria-hidden="true" /><span>{{ item.text }}</span>
      <button type="button" aria-label="关闭提示" @click="dismissToast(item.id)"><X :size="15" aria-hidden="true" /></button>
    </div>
  </aside>
</template>

<style scoped>
.toast-stack { position: fixed; inset: auto 24px 24px auto; margin: 0; padding: 4px; border: 0; background: transparent; max-width: min(420px, calc(100vw - 24px)); overflow: visible; }
.toast-stack:popover-open { display: grid; gap: 10px; }
.toast-message { display: flex; align-items: center; gap: 12px; padding: 17px 20px; border: 1px solid #283142; border-radius: 16px; background: #101216; color: #fff; box-shadow: 0 8px 26px #16213826; font-size: 14px; line-height: 1.6; }
.toast-dot { flex: none; width: 8px; height: 8px; border-radius: 50%; background: #30ce9c; }
[data-kind='error'] .toast-dot { background: #ff7c76; }
button { margin-left: auto; padding: 4px; color: #c3cbd8; }
</style>
