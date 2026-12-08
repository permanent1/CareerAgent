import { expect, test } from '@playwright/test'

test('local administrator mode fills only the account name', async ({ page }) => {
  await page.route('**/api/v1/auth/options', route => route.fulfill({
    json: { data: { dev_admin_login: true }, meta: { request_id: 'test-auth-options' } },
  }))
  await page.goto('/login')
  await expect(page.getByLabel('账号或邮箱')).toHaveValue('admin')
  await expect(page.getByLabel('密码', { exact: true })).toHaveValue('')
})

const pages = [
  ['岗位广场', '/jobs'], ['AI 求职研究', '/research'], ['岗位学习中心', '/learn'],
  ['我的投递', '/applications'], ['个人中心', '/settings'],
] as const

test('desktop navigation, guest redirects and live API status', async ({ page }) => {
  await page.goto('/')
  await expect(page).toHaveURL(/\/jobs$/)
  await expect(page.getByText('API 已连接')).toBeVisible()
  for (const [label, path] of pages) {
    await page.getByRole('navigation').getByRole('link', { name: label }).click()
    if (path === '/jobs') {
      await expect(page.getByRole('heading', { name: label })).toBeAttached()
      await expect(page.getByRole('navigation').getByRole('link', { name: label }))
        .toHaveAttribute('aria-current', 'page')
    } else {
      await expect(page).toHaveURL(url => url.pathname === '/login' && url.searchParams.get('next') === path)
      await expect(page.getByRole('heading', { name: '登录' })).toBeVisible()
    }
  }
  await page.goto('/settings')
  await expect(page).toHaveURL(url => url.pathname === '/login' && url.searchParams.get('next') === '/settings')
  await page.goto('/nonexistent')
  await page.getByRole('link', { name: '返回岗位广场' }).click()
  await expect(page).toHaveURL(/\/jobs$/)
})

test('mobile menu exposes each route without horizontal overflow', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 800 })
  await page.goto('/')
  const menu = page.getByRole('button', { name: '主导航' })
  for (const [label, path] of pages) {
    await menu.click()
    await page.getByRole('navigation').getByRole('link', { name: label }).click()
    await expect(page).toHaveURL(url => path === '/jobs' ? url.pathname === path
      : url.pathname === '/login' && url.searchParams.get('next') === path)
    await expect(menu).toHaveAttribute('aria-expanded', 'false')
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320)
  }
})

test('connection error offers retry and recovers without reloading', async ({ page }) => {
  const status = '**/api/v1/status'
  await page.route(status, route => route.fulfill({ status: 503, body: 'Unavailable' }))
  await page.goto('/')
  await expect(page.getByText('API 连接失败')).toBeVisible()
  await page.unroute(status)
  await page.getByRole('button', { name: '重试连接' }).click()
  await expect(page.getByText('API 已连接')).toBeVisible()
})

test('mobile navigation remains scrollable in a short viewport', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 240 })
  await page.goto('/jobs')
  await page.getByRole('button', { name: '主导航' }).click()
  await page.getByRole('navigation').getByRole('link', { name: '个人中心' }).click({ timeout: 3000 })
  await expect(page).toHaveURL(url => url.pathname === '/login' && url.searchParams.get('next') === '/settings')
})

test('connection works without AbortSignal helper methods', async ({ page }) => {
  await page.addInitScript(() => {
    Object.defineProperty(AbortSignal, 'any', { value: undefined })
    Object.defineProperty(AbortSignal, 'timeout', { value: undefined })
  })
  await page.goto('/jobs')
  await expect(page.getByText('API 已连接')).toBeVisible()
})
