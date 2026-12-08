<script setup lang="ts">
import { X } from 'lucide-vue-next'
withDefaults(defineProps<{ label?: string; disabled?: boolean }>(), { label: '关闭', disabled: false })
</script>
<template>
  <button type="button" class="dialog-close" :aria-label="label" :title="label" :disabled="disabled"><X :size="20" aria-hidden="true" /></button>
</template>
<style scoped>
.dialog-close { display: inline-grid; place-items: center; width: 34px; height: 34px; border: 0; border-radius: 9px; margin-left: auto; background: transparent; color: #67758c; cursor: pointer; flex: none; }
.dialog-close:hover { color: var(--brand); background: var(--blue-light); }
.dialog-close:disabled { opacity: .5; cursor: default; }
</style>
