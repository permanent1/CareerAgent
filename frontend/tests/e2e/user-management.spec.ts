import { expect, test } from '@playwright/test'

test('administrator searches users and edits username, password, role and status', async ({ page }) => {
  const actor = '4dd2f384-510c-43a8-958b-264111fd570a'
  const target = 'd365e6af-f273-4db1-8d7f-044e6655e31a'
  const envelope = (data: unknown) => ({ data, meta: { request_id: 'user-editor-test' } })
  let user = { id: target, username: 'user_before', email: null, role: 'user', status: 'active',
    created_at: '2026-12-01T01:00:00Z', updated_at: '2026-12-01T01:00:00Z', last_login_at: null }
  await page.route('**/api/v1/me', route => route.fulfill({ json: envelope({
    id: actor, username: 'admin', email: null, role: 'admin', csrf_token: 'admin-csrf',
  }) }))
  await page.route('**/api/v1/admin/dashboard', route => route.fulfill({ json: envelope({
    queued_runs: 0, failures: {}, events: [], alerts: [],
  }) }))
  await page.route('**/api/v1/admin/users?*', route => route.fulfill({ json: envelope({
    items: [user], total: 1, page: 1, page_size: 20,
  }) }))
  await page.route(`**/api/v1/admin/users/${target}`, async route => {
    const body = route.request().postDataJSON()
    expect(route.request().headers()['x-csrf-token']).toBe('admin-csrf')
    expect(body.expected_updated_at).toBe(user.updated_at)
    expect(body.password).toBe('abcdef')
    expect(body.reason).toBe('修改用户权限及密码')
    expect(body.role).toBe('admin')
    expect(body.status).toBe('disabled')
    user = { ...user, username: body.username, role: body.role, status: body.status, updated_at: '2026-12-02T01:00:00Z' }
    await route.fulfill({ json: envelope(user) })
  })
  await page.goto('/admin')
  await page.getByRole('button', { name: '用户管理', exact: true }).click()
  const management = page.getByRole('region', { name: '用户管理', exact: true })
  await expect(management.getByText('user_before', { exact: true })).toBeVisible()
  await management.getByRole('button', { name: '编辑用户' }).click()
  const dialog = page.getByRole('dialog', { name: '编辑用户' })
  await dialog.getByLabel('用户名', { exact: true }).fill('user_after')
  await dialog.getByLabel('用户角色').selectOption('admin')
  await dialog.getByLabel('账户状态').selectOption('disabled')
  await dialog.getByLabel('新密码', { exact: true }).fill('abcdef')
  await dialog.getByLabel('确认新密码', { exact: true }).fill('abcdef')
  await dialog.getByLabel('修改原因').fill('修改用户权限及密码')
  await dialog.getByRole('button', { name: '保存用户' }).click()
  await expect(dialog).not.toBeVisible()
  await expect(management.getByText('user_after', { exact: true })).toBeVisible()
  await expect(management.getByText('已停用', { exact: true })).toBeVisible()
  await management.getByRole('button', { name: '编辑用户' }).click()
  await expect(dialog.getByLabel('新密码', { exact: true })).toHaveValue('')
})
