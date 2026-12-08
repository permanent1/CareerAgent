<script setup lang="ts">
import { NButton } from 'naive-ui'
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import {
  getAuthOptions, requestPasswordReset, requestRegistration, resetPassword, signIn, verifyEmail,
  verifyRegistrationPassphrase,
} from '../api/account'
import { ApiError } from '../api/client'
import { setAccount } from '../stores/session'

const props = defineProps<{
  mode: 'login' | 'register' | 'forgot-password' | 'verify-email' | 'reset-password'
}>()
const route = useRoute()
const router = useRouter()
const titles = {
  login: '登录',
  register: '注册账户',
  'forgot-password': '找回密码',
  'verify-email': '验证邮箱并设置密码',
  'reset-password': '重置密码',
}
const email = ref('')
const password = ref('')
const confirmation = ref('')
const token = ref('')
const busy = ref(false)
const issue = ref('')
const notice = ref('')
const devAdminLogin = ref(false)
const passphrase = ref('')
const registrationToken = ref('')
watch(() => props.mode, () => {
  registrationToken.value = ''
  passphrase.value = ''
  password.value = ''
  confirmation.value = ''
  issue.value = ''
  notice.value = ''
})
const isLink = computed(() => props.mode === 'verify-email' || props.mode === 'reset-password')
const nextPath = computed(() => {
  const next = route.query.next
  if (typeof next !== 'string' || !/^\/(?![/\\])/.test(next)) return '/settings'
  const nextRoute = router.resolve(next)
  return nextRoute.path === '/jobs' || nextRoute.meta.requiresAuth ? next : '/settings'
})
const emailPaths = ['/jobs', '/settings', '/research', '/learn', '/applications'] as const
const emailNextPath = computed(() => route.query.next
  ? emailPaths.find(path => path === router.resolve(nextPath.value).path)
  : undefined)

onMounted(() => {
  if (props.mode === 'login') {
    void getAuthOptions().then(options => {
      devAdminLogin.value = options.dev_admin_login
      if (devAdminLogin.value && !email.value) email.value = 'admin'
    }).catch(() => {})
  }
  if (!isLink.value) return
  const value = new URLSearchParams(route.hash.slice(1)).get('token')
  if (value && /^[A-Za-z0-9_-]{43}$/.test(value)) token.value = value
  else issue.value = props.mode === 'verify-email'
    ? '链接无效或缺少验证信息，请联系管理员。'
    : '链接无效或缺少验证信息，请重新发送邮件。'
  if (route.hash) void router.replace({ path: route.path, query: route.query, hash: '' })
})

async function submit() {
  if (busy.value) return
  issue.value = ''
  if ((isLink.value || (props.mode === 'register' && registrationToken.value)) && password.value !== confirmation.value) {
    issue.value = '两次输入的密码不一致。'
    return
  }
  busy.value = true
  try {
    switch (props.mode) {
      case 'login':
        setAccount(await signIn(email.value.trim(), password.value))
        await router.replace(nextPath.value)
        break
      case 'register':
        if (!registrationToken.value) {
          const grant = await verifyRegistrationPassphrase(passphrase.value)
          registrationToken.value = grant.registration_token
          passphrase.value = ''
          email.value = ''
          break
        }
        await requestRegistration(email.value.trim(), password.value, registrationToken.value)
        registrationToken.value = ''
        notice.value = '注册成功，请使用刚设置的用户名和密码登录。'
        break
      case 'forgot-password':
        await requestPasswordReset(email.value.trim(), emailNextPath.value)
        notice.value = '若邮箱已完成注册，密码重置邮件会发送至收件箱。'
        break
      case 'verify-email':
        await verifyEmail(token.value, password.value)
        notice.value = '邮箱验证成功，可以使用新密码登录。'
        break
      case 'reset-password':
        await resetPassword(token.value, password.value)
        setAccount(null)
        notice.value = '密码已重置，请使用新密码登录。'
        break
    }
    password.value = ''
    confirmation.value = ''
  } catch (error) {
    if (error instanceof ApiError && error.code === 'INVALID_REGISTRATION_TOKEN') {
      registrationToken.value = ''
      passphrase.value = ''
    }
    issue.value = error instanceof ApiError && error.code !== 'VALIDATION_ERROR'
      ? error.message
      : '请检查表单内容后重试。'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section class="console-panel auth-panel" aria-labelledby="auth-title">
    <h1 id="auth-title" class="panel-header">{{ titles[mode] }}</h1>
    <div class="auth-content">
      <p v-if="notice" role="status" class="account-notice">{{ notice }}</p>
      <p v-if="issue" role="alert" class="account-error">{{ issue }}</p>
      <p v-if="mode === 'register' && !notice" class="text-muted">
        {{ registrationToken ? '口令已验证，请在 10 分钟内完成注册。' : '请输入管理员提供的注册口令，通过后即可设置用户名和密码。' }}
      </p>
      <p v-if="mode === 'forgot-password'" class="text-muted">仅支持已验证邮箱的旧账号。用户名账号忘记密码请联系管理员。</p>
      <form v-if="!notice && (!isLink || token)" class="account-form" @submit.prevent="submit">
        <label v-if="mode === 'register' && !registrationToken">
          <span>注册口令</span>
          <input v-model="passphrase" type="password" maxlength="128" autocomplete="off" required>
        </label>
        <label v-if="!isLink && (mode !== 'register' || registrationToken)">
          <span>{{ mode === 'register' ? '用户名' : mode === 'login' ? (devAdminLogin ? '账号或邮箱' : '用户名或邮箱') : '邮箱' }}</span>
          <input v-model="email" :type="mode === 'forgot-password' ? 'email' : 'text'"
            :aria-label="mode === 'register' ? '用户名' : undefined"
            :maxlength="mode === 'register' ? 32 : 254" :minlength="mode === 'register' ? 3 : undefined"
            :pattern="mode === 'register' ? '[a-zA-Z0-9_\u4e00-\u9fff]{3,32}' : undefined"
            :autocomplete="mode === 'forgot-password' ? 'email' : 'username'" required>
          <small v-if="mode === 'register'">3–32 位中文、英文字母、数字或下划线，英文字母不区分大小写。</small>
        </label>
        <label v-if="mode === 'login' || isLink || (mode === 'register' && registrationToken)">
          <span>{{ mode === 'login' || mode === 'register' ? '密码' : '新密码' }}</span>
          <input
            v-model="password"
            type="password"
            :minlength="mode === 'login' ? undefined : 6"
            maxlength="128"
            :autocomplete="mode === 'login' ? 'current-password' : 'new-password'"
            required
          >
        </label>
        <label v-if="isLink || (mode === 'register' && registrationToken)">
          <span>{{ mode === 'register' ? '确认密码' : '确认新密码' }}</span>
          <input v-model="confirmation" :aria-label="mode === 'register' ? '确认密码' : '确认新密码'"
            type="password" autocomplete="new-password" required>
          <small>密码至少 6 个字符。</small>
        </label>
        <NButton type="primary" attr-type="submit" :loading="busy" :disabled="busy">
          {{ mode === 'register' && !registrationToken ? '验证口令' : mode === 'forgot-password' ? '发送邮件' : titles[mode] }}
        </NButton>
      </form>
      <nav aria-label="账户操作" class="account-links">
        <template v-if="mode === 'login'">
          <RouterLink :to="{ path: '/register', query: { next: nextPath } }">注册账户</RouterLink>
          <RouterLink :to="{ path: '/forgot-password', query: { next: nextPath } }">找回密码</RouterLink>
        </template>
        <RouterLink v-else :to="{ path: '/login', query: { next: nextPath } }">
          返回登录
        </RouterLink>
        <RouterLink v-if="mode === 'reset-password' && !notice" :to="{ path: '/forgot-password', query: { next: nextPath } }">重新发送重置邮件</RouterLink>
      </nav>
    </div>
  </section>
</template>
