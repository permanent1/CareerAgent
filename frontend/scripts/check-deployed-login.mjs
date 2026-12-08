import assert from 'node:assert/strict'
import { chromium } from 'playwright'

const site = process.env.CAREERAGENT_CHECK_URL
const email = process.env.CAREERAGENT_CHECK_EMAIL
const password = process.env.CAREERAGENT_CHECK_PASSWORD
assert(site && email && password, 'Set CAREERAGENT_CHECK_URL, EMAIL and PASSWORD')
const base = new URL(site)
assert.equal(base.protocol, 'https:')
assert(base.pathname.endsWith('/'))
const aliases = (process.env.CAREERAGENT_CHECK_ALIASES || '').split(',').filter(Boolean)
const browser = await chromium.launch()
const context = await browser.newContext()
let account
try {
  const page = await context.newPage()
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  await page.goto(new URL('login?next=/jobs', base).href, { waitUntil: 'networkidle' })
  await page.getByLabel('用户名或邮箱', { exact: true }).fill(email)
  await page.getByLabel('密码', { exact: true }).fill(password)
  const response = page.waitForResponse(result => result.url().endsWith('/api/v1/auth/login') && result.request().method() === 'POST')
  await page.locator('form').getByRole('button', { name: '登录', exact: true }).click()
  const login = await response
  assert.equal(login.status(), 200, `Browser login rejected: ${(await login.json()).error?.code}`)
  account = (await login.json()).data
  await page.waitForURL(new URL('jobs', base).href)
  await page.reload({ waitUntil: 'networkidle' })
  const me = await context.request.get(new URL('api/v1/me', base).href)
  assert.equal(me.status(), 200)
  assert.equal((await me.json()).data.id, account.id)
  const cookies = await context.cookies(base.href)
  assert(cookies.some(cookie => cookie.name === '__Host-careeragent_session' && cookie.secure && cookie.httpOnly && cookie.path === '/'))
  console.log('browser_login_and_refresh', 'passed')
  const rejected = await context.request.post(new URL('api/v1/auth/login', base).href, {
    headers: { Origin: 'https://untrusted.invalid' },
    data: { email: 'origin-check@invalid.example', password: 'not-an-account' },
  })
  assert.equal(rejected.status(), 403)
  assert.equal((await rejected.json()).error.code, 'INVALID_ORIGIN')
  console.log('foreign_origin_rejected', 'passed')
  for (const alias of aliases) {
    const old = new URL(alias)
    old.pathname = base.pathname + 'login'
    old.search = '?next=/jobs'
    const redirect = await context.request.get(old.href, { maxRedirects: 0 })
    assert([301, 302, 307, 308].includes(redirect.status()), `Alias did not redirect: ${alias}`)
    assert.equal(redirect.headers().location, new URL('login?next=/jobs', base).href)
    await page.goto(old.href, { waitUntil: 'networkidle' })
    assert.equal(new URL(page.url()).origin, base.origin)
    console.log('alias_redirect', old.origin, 'passed')
  }
  assert.deepEqual(errors, [])
} finally {
  if (account) {
    const logout = await context.request.post(new URL('api/v1/auth/logout', base).href, {
      headers: { Origin: base.origin, 'X-CSRF-Token': account.csrf_token },
    })
    assert.equal(logout.status(), 200)
  }
  await browser.close()
}
