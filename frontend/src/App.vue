<script setup lang="ts">
import { NConfigProvider, type GlobalThemeOverrides } from 'naive-ui'
import AppShell from './layouts/AppShell.vue'
import ToastStack from './components/ToastStack.vue'

const theme: GlobalThemeOverrides = {
  common: {
    primaryColor: '#0052d9',
    primaryColorHover: '#0046b8',
    primaryColorPressed: '#003cab',
    borderRadius: '10px',
    fontSize: '13px',
  },
}
</script>

<template>
  <NConfigProvider :theme-overrides="theme">
    <AppShell />
    <ToastStack />
  </NConfigProvider>
</template>
