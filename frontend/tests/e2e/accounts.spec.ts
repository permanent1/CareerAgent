import { randomUUID } from 'node:crypto'
import { expect, test } from '@playwright/test'
import { canRegister, invitation, registerUsername } from './accountHelpers'

test.skip(!canRegister, 'Requires disposable PostgreSQL and a test invitation hash')

test('invitation unlocks username registration, return path and durable private profile', async ({ page }) => {
  const username = '用户_' + randomUUID().replaceAll('-', '').slice(0, 20)
  const password = 'local-browser-test-password'
  await page.goto('/learn')
  await expect(page).toHaveURL(url => url.pathname === '/login' && url.searchParams.get('next') === '/learn')
  await page.getByRole('link', { name: '注册账户' }).click()
  await expect(page.getByLabel('用户名', { exact: true })).toHaveCount(0)
  await page.getByLabel('注册口令').fill('wrong-invitation')
  await page.getByRole('button', { name: '验证口令' }).click()
  await expect(page.locator('.auth-panel').getByRole('alert')).toHaveText('注册口令不正确。')
  await expect(page.getByLabel('用户名', { exact: true })).toHaveCount(0)
  await page.getByLabel('注册口令').fill(invitation)
  await page.getByRole('button', { name: '验证口令' }).click()
  await expect(page.getByLabel('注册口令')).toHaveCount(0)
  await page.getByLabel('用户名', { exact: true }).fill(username)
  await page.getByLabel('密码', { exact: true }).fill(password)
  await page.getByLabel('确认密码').fill(password + '-mismatch')
  await page.getByRole('button', { name: '注册账户', exact: true }).click()
  await expect(page.locator('.auth-panel').getByRole('alert')).toHaveText('两次输入的密码不一致。')
  await page.getByLabel('确认密码').fill(password)
  await page.getByRole('button', { name: '注册账户', exact: true }).click()
  await expect(page.getByText(/注册成功/)).toBeVisible()
  await page.getByRole('link', { name: '返回登录' }).click()
  await expect(page).toHaveURL(url => url.pathname === '/login' && url.searchParams.get('next') === '/learn')
  await page.getByLabel(/账号或邮箱|用户名或邮箱/).fill(username.toUpperCase())
  await page.getByLabel('密码', { exact: true }).fill(password)
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await expect(page).toHaveURL(/\/learn$/)
  await page.getByRole('link', { name: '个人中心', exact: true }).click()
  await page.getByLabel('学校', { exact: true }).fill('用户名注册验收大学')
  await page.getByRole('button', { name: '保存档案' }).click()
  await expect(page.getByText('档案已保存。')).toBeVisible()
  await page.reload()
  await expect(page.getByLabel('学校', { exact: true })).toHaveValue('用户名注册验收大学')
  await expect(page.getByText(username, { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '退出登录' }).click()
  await page.goto('/applications')
  await expect(page).toHaveURL(url => url.pathname === '/login' && url.searchParams.get('next') === '/applications')
})

test('a shared browser session switches username profiles and preserves untouched lists', async ({ page, request }) => {
  const password = 'local-browser-test-password'
  const names = ['first_' + randomUUID().replaceAll('-', '').slice(0, 20), 'other_' + randomUUID().replaceAll('-', '').slice(0, 20)] as const
  for (const username of names) await registerUsername(request, username, password)
  const [first, second] = names
  const login = await page.request.post('/api/v1/auth/login', { data: { username: first, password } })
  const csrf = (await login.json()).data.csrf_token
  const categories = ['后端、平台', '后端、平台']
  expect((await page.request.patch('/api/v1/profile', {
    headers: { 'X-CSRF-Token': csrf },
    data: { profile_version: 1, school: '账户 A 的学校', target_categories: categories },
  })).ok()).toBe(true)
  await page.goto('/settings')
  const school = page.getByLabel('学校', { exact: true })
  await expect(school).toHaveValue('账户 A 的学校')
  await school.fill('账户 A 的新学校')
  await page.getByRole('button', { name: '保存档案' }).click()
  await expect(page.getByText('档案已保存。')).toBeVisible()
  const profile = await page.request.get('/api/v1/profile', { headers: { 'X-CSRF-Token': csrf } })
  expect((await profile.json()).data.target_categories).toEqual(categories)
  const otherTab = await page.context().newPage()
  expect((await otherTab.request.post('/api/v1/auth/login', { data: { username: second, password } })).ok()).toBe(true)
  await page.bringToFront()
  await page.evaluate(() => window.dispatchEvent(new Event('focus')))
  await expect(page.getByText(second, { exact: true })).toBeVisible()
  await expect(school).toHaveValue('')
})
