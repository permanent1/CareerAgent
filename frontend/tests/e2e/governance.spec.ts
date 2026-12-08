import { readFile } from 'node:fs/promises'
import { expect, test } from '@playwright/test'
import { canRegister, registerUsername } from './accountHelpers'

test('account can submit feedback, export data and track deletion after sign-out', async ({ page, request }) => {
  test.skip(!canRegister, 'Requires disposable PostgreSQL and a test invitation hash')
  const username = 'privacy_' + crypto.randomUUID().replaceAll('-', '').slice(0, 20)
  const password = 'private-e2e-password-1'
  await registerUsername(request, username, password)
  expect((await page.request.post('/api/v1/auth/login', { data: { username, password } })).status()).toBe(200)
  await page.goto('/admin')
  await expect(page.getByRole('heading', { name: '需要管理员权限' })).toBeVisible()
  await page.goto('/settings')
  await page.getByRole('button', { name: '网站反馈' }).click()
  const dialog = page.getByRole('dialog', { name: '提交反馈' })
  await dialog.getByLabel('反馈内容').fill('建议给岗位数据增加更新提示。')
  await dialog.getByRole('button', { name: '提交反馈' }).click()
  await expect(dialog.getByText(/反馈已提交/)).toBeVisible()
  await dialog.getByRole('button', { name: '关闭' }).click()
  await page.getByRole('button', { name: '查看反馈进度' }).click()
  await expect(page.getByText('建议给岗位数据增加更新提示。')).toBeVisible()
  const exportFile = page.waitForEvent('download')
  await page.getByRole('button', { name: '导出账户数据' }).click()
  const download = await exportFile
  const exportedPath = await download.path()
  expect(download.suggestedFilename()).toBe('careeragent-account.json')
  const records = JSON.parse(await readFile(exportedPath, 'utf-8')).records
  expect(records.users[0].username).toBe(username)
  expect(records.users[0].email).toBeNull()
  expect(records.users[0].password_hash).toBeUndefined()
  await page.getByText('删除账户与个人数据', { exact: true }).click()
  await page.getByLabel('当前密码').fill(password)
  await page.getByLabel('输入「删除我的账户」').fill('删除我的账户')
  await page.getByRole('button', { name: '确认删除账户' }).click()
  await expect(page.getByRole('heading', { name: '账户删除进度' })).toBeVisible()
  await expect(page.getByText('等待清理', { exact: true })).toBeVisible()
  const receiptUrl = await page.getByLabel('查询凭证链接').inputValue()
  await page.reload()
  await expect(page.getByLabel('查询凭证链接')).toHaveValue(receiptUrl)
  expect((await page.request.get('/api/v1/me')).status()).toBe(401)
})

test('admin can review feedback and inspect aggregate dashboard in the console', async ({ page }) => {
  const respond = (data: unknown) => ({ json: { data, meta: { request_id: 'test-governance' } } })
  await page.route('**/api/v1/me', route => route.fulfill(respond({
    id: 'a0413aa5-c6f1-4df6-8024-b39270a3c1c5', email: 'admin@example.com', role: 'admin', csrf_token: 'test',
  })))
  const item = { id: '1c95adfb-05f0-4327-ac9d-4a089348db2d', target_type: 'general',
    message: '建议完善资源更新时间。', category: 'quality', status: 'open', created_at: '2026-11-30T00:00:00Z' }
  let handled = false
  await page.route('**/api/v1/admin/dashboard', route => route.fulfill(respond({
    queued_runs: 1, failures: { RUN_TIMEOUT: 2 }, alerts: ['RESEARCH_QUEUE_DELAYED'],
    events: [{ day: '2026-11-30', event_name: 'official_application_clicked', event_version: 1, count: 5 }],
  })))
  await page.route('**/api/v1/admin/feedback?**', route => route.fulfill(respond({
    items: [handled ? { ...item, status: 'resolved', resolution_note: '已添加更新时间。' } : item],
  })))
  await page.route('**/api/v1/admin/feedback/' + item.id, route => {
    expect(route.request().method()).toBe('PATCH')
    expect(route.request().postDataJSON()).toEqual({ status: 'resolved', reason: '已添加更新时间。' })
    handled = true
    return route.fulfill(respond({ ...item, status: 'resolved' }))
  })
  await page.goto('/admin')
  await expect(page.getByText('官方投递链接点击').filter({ visible: true })).toBeVisible()
  await expect(page.getByText('有研究任务排队超过 5 分钟')).toBeVisible()
  await page.getByRole('button', { name: '用户反馈' }).click()
  await page.getByRole('button', { name: '处理反馈' }).click()
  const dialog = page.getByRole('dialog', { name: '处理反馈' })
  await dialog.getByLabel('处理原因').fill('已添加更新时间。')
  await dialog.getByRole('button', { name: '保存处理结果' }).click()
  await expect(page.getByText('处理说明 已添加更新时间。')).toBeVisible()
})
