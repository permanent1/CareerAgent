import { ref } from 'vue'

export type Toast = { id: number; text: string; kind: 'success' | 'error' }
export const toasts = ref<Toast[]>([])
let sequence = 0
export function dismissToast(id: number) { toasts.value = toasts.value.filter(item => item.id !== id) }
export function notify(text: string, kind: Toast['kind'] = 'success') {
  const id = ++sequence
  toasts.value = [...toasts.value.slice(-3), { id, text, kind }]
  setTimeout(() => dismissToast(id), kind === 'error' ? 7000 : 4000)
}

export function mutationMessage(method: string, path: string, status: number) {
  if (status === 202) return '任务已提交，可在页面查看进度'
  if (path.includes('/saved-jobs/')) return method === 'DELETE' ? '已取消收藏' : '已收藏岗位'
  if (path.includes('/notifications/')) return '通知状态已更新'
  if (path.includes('/profile/skills')) return method === 'DELETE' ? '已移除技能' : '已添加技能'
  if (path.endsWith('/profile')) return '个人档案与隐私设置已保存'
  if (path.includes('/resumes')) return method === 'DELETE' ? '已删除简历及关联资料' : path.endsWith('/confirm') ? '简历已确认并写入档案' : '简历已上传，请核对解析结果'
  if (path.includes('/applications')) return '投递记录已更新'
  if (path.includes('/saved-searches')) return method === 'DELETE' ? '已删除保存的搜索' : '搜索条件已保存'
  if (path.includes('/subscriptions')) return '岗位订阅已更新'
  if (path.includes('/progress')) return '学习进度与匹配设置已保存'
  if (path.includes('/learning/plans')) return '学习计划已更新'
  if (path.endsWith('/logout')) return '已退出登录'
  if (path.endsWith('/login')) return '登录成功'
  if (path.endsWith('/cancel')) return '已请求取消任务'
  if (path.includes('/feedback')) return '反馈已提交'
  return '操作已完成'
}

export function isMutation(method: string, path: string) {
  return ['POST', 'PUT', 'PATCH', 'DELETE'].includes(method) &&
    !/\/learning\/graph$|\/research\/answer$|\/jobs\/[^/]+\/match$|\/auth\/options$/.test(path)
}
