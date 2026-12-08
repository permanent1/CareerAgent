<script setup lang="ts">
import { Bell, Menu, X } from 'lucide-vue-next'
import { nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { RouterLink, RouterView, useRoute, useRouter } from 'vue-router'
import { signOut } from '../api/account'
import { ApiError } from '../api/client'
import ServiceStatus from '../components/ServiceStatus.vue'
import { workspacePages } from '../router'
import { account, restoreAccount, setAccount } from '../stores/session'

const route = useRoute()
const router = useRouter()
const menuOpen = ref(false)
const menuButton = ref<HTMLButtonElement>()
const workspace = ref<HTMLElement>()
const signedOutError = ref('')
const signingOut = ref(false)

function refreshSession() {
  if (!document.hidden) void restoreAccount(true)
}

onMounted(() => {
  void restoreAccount()
  window.addEventListener('focus', refreshSession)
  document.addEventListener('visibilitychange', refreshSession)
})
onUnmounted(() => {
  window.removeEventListener('focus', refreshSession)
  document.removeEventListener('visibilitychange', refreshSession)
})

async function logout() {
  if (!account.value || signingOut.value) return
  signedOutError.value = ''
  signingOut.value = true
  try {
    await signOut(account.value.csrf_token)
  } catch (error) {
    if (!(error instanceof ApiError && error.status === 401)) {
      if (error instanceof ApiError && error.code === 'INVALID_CSRF_TOKEN') {
        await restoreAccount(true)
      }
      signedOutError.value = '退出失败，请重试。'
      return
    }
  } finally {
    signingOut.value = false
  }
  await router.replace('/jobs')
  setAccount(null)
}

watch(() => account.value?.id, id => {
  if (!id && route.meta.requiresAuth) {
    void router.replace({ path: '/login', query: { next: route.fullPath } })
  }
})

watch(() => route.fullPath, async () => {
  if (menuOpen.value) {
    menuOpen.value = false
    await nextTick()
    workspace.value?.focus({ preventScroll: true })
  }
})

function closeMenu() {
  if (!menuOpen.value) return
  menuOpen.value = false
  menuButton.value?.focus()
}
</script>

<template>
  <a class="skip-link" href="#workspace">跳到工作区</a>
  <header class="site-header" @keydown.esc="closeMenu">
    <div class="shell header-content">
      <button
        ref="menuButton"
        type="button"
        class="mobile-toggle"
        aria-label="主导航"
        aria-controls="workspace-navigation"
        :aria-expanded="menuOpen"
        @click="menuOpen = !menuOpen"
      >
        <component :is="menuOpen ? X : Menu" :size="18" aria-hidden="true" />
      </button>
      <RouterLink class="brand" to="/jobs" aria-label="CareerAgent 岗位广场" @click="menuOpen = false">
        <span class="brand-mark" aria-hidden="true">CA</span>
        CareerAgent
      </RouterLink>
      <nav
        id="workspace-navigation"
        class="workspace-navigation"
        :class="{ 'is-open': menuOpen }"
        aria-label="主导航"
      >
        <RouterLink
          v-for="item in workspacePages"
          :key="item.path"
          :to="item.path"
          class="nav-link"
          @click="route.path === item.path && closeMenu()"
        >
          <component :is="item.icon" :size="15" aria-hidden="true" />
          {{ item.label }}
        </RouterLink>
      </nav>
      <div class="session-controls">
        <template v-if="account">
          <div v-if="route.path === '/jobs'" id="job-import-action" class="desktop-job-import"></div>
          <RouterLink v-if="account.role === 'admin'" to="/admin">运营后台</RouterLink>
          <RouterLink class="notification-link" :to="{ path: '/applications', query: { tab: 'notifications' } }" aria-label="站内通知"><Bell :size="17" aria-hidden="true" /></RouterLink>
          <RouterLink class="account-email" to="/settings" :title="account.username || account.email || '我的账号'">
            <span aria-hidden="true" class="account-initial">{{ (account.username || account.email || '我').charAt(0).toUpperCase() }}</span>
            <span>{{ account.username || (account.email === 'admin@careeragent.example.com' ? 'admin' : account.email) }}</span>
          </RouterLink>
          <button type="button" :disabled="signingOut" @click="logout">退出登录</button>
        </template>
        <RouterLink v-else to="/login">登录</RouterLink>
      </div>
    </div>
  </header>
  <ServiceStatus :show-job-sources="route.path === '/jobs'" />
  <main id="workspace" ref="workspace" class="shell workspace" tabindex="-1">
    <p v-if="signedOutError" role="alert" class="account-error mb-3">{{ signedOutError }}</p>
    <RouterView :key="route.meta.requiresAuth ? `${route.path}:${account?.csrf_token}` : route.path" />
  </main>
</template>
