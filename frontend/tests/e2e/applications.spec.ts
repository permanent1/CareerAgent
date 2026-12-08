import { expect, test } from '@playwright/test'
import { canRegister, registerUsername } from './accountHelpers'

test('manual application follows the account across reload with a durable stage history', async ({ page, request }) => {
  test.skip(!canRegister, 'Requires disposable PostgreSQL and a test invitation hash')
  const username = `apply_${crypto.randomUUID().replaceAll('-', '').slice(0, 20)}`
  const password = 'real-browser-application-test'
  await registerUsername(request, username, password)
  expect((await page.request.post('/api/v1/auth/login', { data: { username, password } })).status()).toBe(200)
  await page.goto('/applications')
  await page.getByRole('button', { name: '新增投递' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('企业名称').fill('浏览器验收企业')
  await dialog.getByLabel('职位名称').fill('服务端工程师')
  await dialog.getByLabel('实际投递日期').fill('2026-11-26')
  await dialog.getByLabel('投递备注').fill('准备补充项目记录')
  await dialog.getByRole('button', { name: '保存记录' }).click()
  await expect(dialog).toHaveCount(0)
  await page.getByRole('region', { name: '投递看板' }).getByRole('button', { name: '服务端工程师' }).click()
  await dialog.getByLabel('投递阶段').selectOption('interview')
  await dialog.getByLabel('备注所属阶段').selectOption('assessment')
  await dialog.getByLabel('笔试知识点').fill('操作系统、索引失效')
  await dialog.getByLabel('手撕代码题').fill('LRU 缓存\nclass Cache:\n    pass')
  await dialog.getByLabel('备注所属阶段').selectOption('interview')
  await dialog.getByLabel('面试问答').fill('一面：线程池、事务隔离级别')
  await dialog.getByLabel('阶段变更说明').fill('收到一面安排')
  await dialog.getByRole('button', { name: '保存记录' }).click()
  await expect(dialog).toHaveCount(0)
  await page.reload()
  await page.getByRole('button', { name: '表格' }).click()
  const row = page.getByRole('row').filter({ hasText: '服务端工程师' })
  await expect(row).toContainText('面试')
  await expect(row).toContainText('2026-11-26')
  await row.getByRole('button', { name: '编辑' }).click()
  await expect(dialog.getByLabel('投递备注')).toHaveValue('准备补充项目记录')
  await expect(dialog.getByLabel('面试问答')).toHaveValue('一面：线程池、事务隔离级别')
  await dialog.getByLabel('备注所属阶段').selectOption('assessment')
  await expect(dialog.getByLabel('笔试知识点')).toHaveValue('操作系统、索引失效')
  await expect(dialog.getByLabel('手撕代码题')).toHaveValue('LRU 缓存\nclass Cache:\n    pass')
  await dialog.getByText('阶段历史', { exact: true }).click()
  await expect(dialog.getByText('收到一面安排')).toBeVisible()
  await dialog.getByRole('button', { name: '关闭' }).click()

  let finishArchivedRequest = () => {}
  let startArchivedRequest = () => {}
  const archiveRequest = new Promise<void>(resolve => { startArchivedRequest = resolve })
  await page.route('**/api/v1/applications?**', async route => {
    if (new URL(route.request().url()).searchParams.get('archived') === 'true') {
      await new Promise<void>(resolve => { finishArchivedRequest = resolve; startArchivedRequest() })
    }
    await route.continue()
  })
  const archived = page.getByLabel('查看已归档')
  await archived.check()
  await archiveRequest
  const activeResponse = page.waitForResponse(response => new URL(response.url()).searchParams.get('archived') === 'false')
  await archived.uncheck()
  await activeResponse
  const archiveResponse = page.waitForResponse(response => new URL(response.url()).searchParams.get('archived') === 'true')
  finishArchivedRequest()
  await archiveResponse
  await expect(row).toBeVisible()
})
