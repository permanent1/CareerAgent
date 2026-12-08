<script setup lang="ts">
import CloseButton from './CloseButton.vue'
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { editManagedUser, managedUsers, type ManagedUser } from '../api/operations'
import { account, setAccount } from '../stores/session'
import { formatJobDate } from './jobPresentation'

const router = useRouter()
const query = ref('')
const page = ref(1)
const total = ref(0)
const rows = ref<ManagedUser[]>([])
const busy = ref(false)
const error = ref('')
const editError = ref('')
const notice = ref('')
const selected = ref<ManagedUser>()
const username = ref('')
const password = ref('')
const confirmation = ref('')
const role = ref<'user' | 'admin'>('user')
const status = ref<'active' | 'disabled'>('active')
const reason = ref('')
const dialog = ref<HTMLDialogElement>()

async function load() {
  busy.value = true
  error.value = ''
  try {
    const result = await managedUsers(query.value.trim(), page.value)
    rows.value = result.items
    total.value = result.total
  } catch (cause) { error.value = cause instanceof Error ? cause.message : '读取用户失败。' }
  finally { busy.value = false }
}

function edit(user: ManagedUser) {
  selected.value = user
  username.value = user.username || ''
  password.value = confirmation.value = reason.value = editError.value = ''
  role.value = user.role
  status.value = user.status === 'disabled' ? 'disabled' : 'active'
  dialog.value?.showModal()
}

function close() {
  password.value = confirmation.value = ''
  dialog.value?.close()
}

async function save() {
  const csrf = account.value?.csrf_token
  if (!selected.value || !csrf || busy.value) return
  editError.value = ''
  if (password.value !== confirmation.value) { editError.value = '两次输入的新密码不一致。'; return }
  busy.value = true
  try {
    const body = {
      expected_updated_at: selected.value.updated_at,
      username: username.value.trim() || null,
      role: role.value,
      status: status.value,
      reason: reason.value.trim(),
      ...(password.value ? { password: password.value } : {}),
    }
    const changed = body.username !== selected.value.username || body.role !== selected.value.role || body.status !== selected.value.status || Boolean(password.value)
    await editManagedUser(selected.value.id, body, csrf)
    const self = selected.value.id === account.value?.id
    close()
    if (changed && self) {
      setAccount(null)
      await router.replace('/login')
      return
    }
    notice.value = changed ? '用户已更新，原有登录会话已失效，请该用户重新登录。' : '用户信息未发生变化。'
    await load()
  } catch (cause) { editError.value = cause instanceof Error ? cause.message : '保存失败。' }
  finally { busy.value = false }
}

onMounted(() => { void load() })
</script>

<template>
  <section class="study-stack" aria-label="用户管理">
    <form class="study-actions" @submit.prevent="page = 1; load()">
      <label>搜索用户<input v-model="query" maxlength="100" placeholder="用户名或邮箱" /></label>
      <button class="job-control" type="submit" :disabled="busy">搜索用户</button>
      <span>共 {{ total }} 个用户</span>
    </form>
    <p class="text-muted">可以修改用户名、密码、角色和账户状态。个人档案、投递及收藏保持原用户归属。</p>
    <p v-if="error" role="alert" class="account-error">{{ error }}</p>
    <p v-if="notice" role="status" class="account-notice">{{ notice }}</p>
    <div class="ops-table"><table>
      <thead><tr><th>用户名 / 原邮箱</th><th>角色</th><th>账户状态</th><th>注册时间</th><th>最后登录</th><th>操作</th></tr></thead>
      <tbody><tr v-for="user in rows" :key="user.id">
        <td><strong>{{ user.username || '邮箱账号' }}</strong><div>{{ user.email || '未设置邮箱' }}</div></td>
        <td>{{ user.role === 'admin' ? '管理员' : '普通用户' }}</td>
        <td>{{ { active: '正常', disabled: '已停用', deletion_pending: '删除处理中' }[user.status] || user.status }}</td>
        <td>{{ formatJobDate(user.created_at, true) }}</td><td>{{ formatJobDate(user.last_login_at, true) }}</td>
        <td><button class="job-control" type="button" :disabled="busy || user.status === 'deletion_pending'" @click="edit(user)">编辑用户</button></td>
      </tr></tbody>
    </table></div>
    <p v-if="!busy && !rows.length">暂无符合条件的用户。</p>
    <div class="study-actions">
      <button class="job-control" type="button" :disabled="busy || page <= 1" @click="page--; load()">上一页</button>
      <span>第 {{ page }} / {{ Math.max(1, Math.ceil(total / 20)) }} 页</span>
      <button class="job-control" type="button" :disabled="busy || page * 20 >= total" @click="page++; load()">下一页</button>
    </div>
    <dialog ref="dialog" class="ops-dialog console-panel" aria-labelledby="user-editor-title" @close="password = confirmation = ''">
      <header class="panel-header study-actions ops-header"><h2 id="user-editor-title">编辑用户</h2><CloseButton :disabled="busy" @click="close" /></header>
      <form class="study-body study-stack" @submit.prevent="save">
        <label>用户名<input v-model="username" minlength="3" maxlength="32" pattern="[a-zA-Z0-9_\u4e00-\u9fff]{3,32}" :required="!selected?.email" /></label>
        <p v-if="selected?.email" class="text-muted">原邮箱 {{ selected.email }} 保留，可继续作为登录账号。</p>
        <label>用户角色<select v-model="role"><option value="user">普通用户</option><option value="admin">管理员</option></select></label>
        <label>账户状态<select v-model="status"><option value="active">正常</option><option value="disabled">停用</option></select></label>
        <label>新密码<input v-model="password" type="password" minlength="6" maxlength="128" autocomplete="new-password" placeholder="留空则不修改密码" /></label>
        <label>确认新密码<input v-model="confirmation" type="password" minlength="6" maxlength="128" autocomplete="new-password" :required="Boolean(password)" /></label>
        <p class="text-muted">密码至少 6 位。修改账号、权限、状态或密码后，该用户需要重新登录；修改本人信息也会退出当前登录。</p>
        <label>修改原因<textarea v-model="reason" minlength="2" maxlength="1500" required rows="2" /></label>
        <p v-if="editError" class="account-error" role="alert">{{ editError }}</p>
        <button class="job-control primary-control" type="submit" :disabled="busy">保存用户</button>
      </form>
    </dialog>
  </section>
</template>
