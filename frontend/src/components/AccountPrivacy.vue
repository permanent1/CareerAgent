<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { exportAccount, myFeedback, requestDeletion, type Feedback } from '../api/operations'
import { account, setAccount } from '../stores/session'
import FeedbackDialog from './FeedbackDialog.vue'

const router = useRouter()
const password = ref('')
const confirm = ref('')
const err = ref('')
const busy = ref(false)
const items = ref<Feedback[]>()
const page = ref(0)
const labels: Record<Feedback['status'], string> = { open: '待处理', in_review: '处理中', resolved: '已解决', rejected: '已关闭' }

async function work(task: () => Promise<void>) {
  if (!account.value || busy.value) return
  busy.value = true
  err.value = ''
  try { await task() }
  catch (cause) { err.value = cause instanceof Error ? cause.message : '操作失败，请重试。' }
  finally { busy.value = false }
}

function download() {
  return work(async () => {
    const content = await exportAccount()
    const address = URL.createObjectURL(new Blob([JSON.stringify(content, null, 2)], { type: 'application/json' }))
    const link = document.createElement('a')
    link.href = address
    link.download = 'careeragent-account.json'
    link.click()
    window.setTimeout(() => URL.revokeObjectURL(address), 1000)
  })
}

function removeAccount() {
  const csrf = account.value?.csrf_token
  if (!csrf || confirm.value !== '删除我的账户') return
  return work(async () => {
    const receipt = await requestDeletion({ password: password.value, confirmation: '删除我的账户' }, csrf)
    password.value = ''
    await router.replace({ path: '/account-deletion', hash: '#' + receipt.id + '.' + receipt.status_token })
    setAccount(null)
  })
}

function loadFeedback(next: number) {
  return work(async () => { items.value = (await myFeedback(next * 40)).items; page.value = next })
}
</script>

<template>
  <section id="feedback" class="console-panel">
    <header class="panel-header study-actions ops-header"><h2>我的反馈</h2><FeedbackDialog target="general" label="网站反馈" /></header>
    <div class="study-body study-stack">
      <button type="button" class="job-link" :disabled="busy" @click="loadFeedback(0)">{{ items ? '刷新反馈' : '查看反馈进度' }}</button>
      <p v-if="items && !items.length">暂无反馈记录。</p>
      <ul v-else-if="items" class="study-stack"><li v-for="item in items" :key="item.id" class="study-card study-stack">
        <strong>{{ labels[item.status] }}</strong><p>{{ item.message }}</p><p v-if="item.resolution_note">处理说明 {{ item.resolution_note }}</p>
      </li></ul>
      <div v-if="page || items?.length === 40" class="study-actions">
        <button type="button" class="job-control" :disabled="busy || !page" @click="loadFeedback(page - 1)">上一页</button>
        <button type="button" class="job-control" :disabled="busy || items?.length !== 40" @click="loadFeedback(page + 1)">下一页</button>
      </div>
    </div>
  </section>
  <section class="console-panel">
    <header class="panel-header"><h2>隐私与账户数据</h2></header>
    <div class="study-body study-stack">
      <div class="study-actions"><button type="button" class="job-control" :disabled="busy" @click="download">导出账户数据</button>
        <span>导出 JSON 包含档案、岗位、研究、学习和投递记录。简历原件可在简历管理下载。</span></div>
      <details class="study-card"><summary>删除账户与个人数据</summary>
        <form class="study-stack" @submit.prevent="removeAccount">
          <p>提交后所有会话立即退出，后台将清理私有数据及文件。请保存随后显示的查询凭证。</p>
          <label>当前密码<input v-model="password" type="password" required autocomplete="current-password" /></label>
          <label>输入「删除我的账户」<input v-model="confirm" required /></label>
          <button type="submit" class="job-control danger-control" :disabled="busy || confirm !== '删除我的账户'">确认删除账户</button>
        </form>
      </details>
      <p v-if="err" class="account-error" role="alert">{{ err }}</p>
    </div>
  </section>
</template>
