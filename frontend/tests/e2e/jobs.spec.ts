import { expect, test, type Page, type Route } from '@playwright/test'
import type { components } from '../../src/api/schema'

type Schemas = components['schemas']
const platform: Schemas['JobDetail'] = {
  recommendation: { score: 78, available_weight: 80, version: 'recommendation-v1', mode: 'quality', collaborative_available: false, dimensions: [
    { key: 'company', label: '公司与来源可信度', weight: 25, score: 70, explanation: '基于已披露来源，不是企业声誉评级。' },
    { key: 'salary', label: '薪资水平', weight: 20, score: null, explanation: '薪资未披露，不计分。' },
    { key: 'resume', label: '简历技能关联', weight: 40, score: 80, explanation: '仅使用授权技能证据。' },
    { key: 'freshness', label: '岗位时效', weight: 15, score: 60, explanation: '依据最近核验时间。' },
  ] },
  id: 'ba55c6ec-d6bb-4724-b159-b9d034fb46dc', title: '平台工程师', company_name: '腾讯',
  location_text: '北京', job_category: 'software_engineering', employment_type: 'full_time',
  degree_requirement: 'bachelor', graduation_year: 2027, min_experience_months: 12,
  salary_min: null, salary_max: null, salary_currency: null, salary_period: null,
  description_summary: '负责平台工程与服务交付。', skills: ['Python', 'PostgreSQL'],
  source_name: '示例招聘合作方', source_url: 'https://careers.example.com/jobs/123-platform', source_kind: 'source_page',
  recruitment_url: 'https://careers.example.com/apply', posted_at: '2026-10-01T00:00:00Z', first_seen_at: '2026-10-02T00:00:00Z',
  last_verified_at: '2026-10-03T00:00:00Z', verification_status: 'stale', visibility: 'public',
  current_snapshot_id: '9078cbfa-4678-4d03-b7cf-6f2361df20db', deadline_at: null, saved: false, shared_with_members: false,
  description: '历经多版本的原始平台 JD。', responsibilities: ['建设可观测平台'],
  requirements: ['具备 Python 开发经验'], evidence: [{ field_name: 'skills', source_excerpt: '具备 Python 开发经验',
    char_start: null, char_end: null, extraction_method: 'rules_v1' }],
}
const dataJob: Schemas['JobDetail'] = {
  ...platform, id: 'd5d4c929-ec0d-4b00-a81c-10a3e2f687a5', title: '数据工程师', location_text: '上海',
  verification_status: 'open_confirmed',
}
const imported: Schemas['JobDetail'] = {
  ...platform, id: '9a1ea06a-838f-4bef-9344-f55076d292ca', title: '我的私有岗位',
  source_name: '手动导入', source_url: null, source_kind: 'user_text', visibility: 'private',
  recruitment_url: null, verification_status: 'unverified', last_verified_at: null,
}
const previous = '00512b78-228f-4fc5-97cd-3defa794954e'
const demoAccount: Schemas['Me'] = {
  id: 'b0a51f7c-ccfd-4587-b1fa-14fb0e1fa7b9', email: 'jobs@example.com', role: 'user',
  csrf_token: 'jobs-session-token',
}

function envelope<T>(data: T) {
  return { data, meta: { request_id: 'jobs-test' } }
}

const savedId = '2ada0a30-1215-4b15-af34-9649c6d4df71'

test('offers official links only for companies with visible campus jobs', async ({ page }) => {
  await page.route('**/api/v1/jobs?*', route => route.fulfill({ json: envelope({
    items: [], total: 0, page: 1, page_size: 20, semantic_status: 'not_requested',
    company_facets: [{ name: '腾讯', count: 2 }, { name: '字节跳动', count: 1 }],
  }) }))
  await page.goto('/jobs')
  const directory = page.locator('.careers-directory')
  await expect(directory.getByRole('link', { name: /腾讯/ })).toHaveAttribute('href', 'https://join.qq.com/post.html')
  await expect(directory.getByRole('link', { name: /字节跳动/ })).toHaveAttribute('href', 'https://jobs.bytedance.com/campus/position')
  await expect(directory.getByRole('link', { name: /国家大学生就业服务平台/ })).toBeVisible()
  await expect(directory.locator('a[href*="social"], a[href*="experienced"]')).toHaveCount(0)
  await expect(directory.getByRole('link', { name: /小米/ })).toHaveCount(0)
  await expect(page.getByRole('combobox', { name: '公司', exact: true }).locator('option')).toHaveText(['全部公司', '腾讯（2）', '字节跳动（1）'])
  await expect(page.getByRole('region', { name: '岗位详情' })).toHaveCount(0)
  await page.route('**/api/v1/jobs?*', route => route.fulfill({ json: envelope({
    items: [], total: 0, page: 1, page_size: 20, semantic_status: 'not_requested', company_facets: [],
  }) }))
  await page.reload()
  await expect(directory.getByRole('link', { name: /腾讯|字节跳动/ })).toHaveCount(0)
  await expect(page.getByRole('combobox', { name: '公司', exact: true }).locator('option')).toHaveText(['全部公司'])
})

async function installJobsApi(page: Page, signedIn = false) {
  let activeSession = signedIn
  let importedJob = false
  let saved: Schemas['SavedSearchItem'] | undefined
  const bookmarks = new Set<string>()
  function authorized(route: Route) {
    return activeSession && route.request().headers()['x-csrf-token'] === demoAccount.csrf_token
  }
  await page.route('**/api/v1/me', route => activeSession
    ? route.fulfill({ json: envelope(demoAccount) })
    : route.fulfill({ status: 401 }))
  await page.route('**/api/v1/auth/login', route => {
    activeSession = true
    return route.fulfill({ json: envelope(demoAccount) })
  })
  await page.route('**/api/v1/auth/logout', route => {
    if (!authorized(route)) return route.fulfill({ status: 403 })
    activeSession = false
    return route.fulfill({ json: envelope({ status: 'signed_out' }) })
  })
  await page.route('**/api/v1/jobs?*', route => {
    const params = new URL(route.request().url()).searchParams
    const q = params.get('q')
    const city = params.get('city')
    const degree = params.get('degree')
    const items = [platform, dataJob, ...(authorized(route) && importedJob ? [imported] : [])]
      .filter(item => (!q || item.title.includes(q)) && (!city || item.location_text === city)
        && (!degree || item.degree_requirement === degree))
      .filter(item => params.get('scope') !== 'private' || item.visibility === 'private')
    return route.fulfill({ json: envelope({
      items: items.map(item => ({ ...item, saved: activeSession && bookmarks.has(item.id) })),
      company_facets: [{ name: '腾讯', count: 2 }],
      total: items.length, page: Number(params.get('page') ?? 1), page_size: 20,
      semantic_status: q ? 'keyword_only' : 'not_requested',
    }) })
  })
  await page.route('**/api/v1/jobs/*', route => {
    const job = [platform, dataJob, imported].find(item => route.request().url().endsWith('/' + item.id))
    if (job?.visibility === 'private' && !authorized(route)) return route.fulfill({ status: 404 })
    if (job) return route.fulfill({ json: envelope({ ...job, saved: activeSession && bookmarks.has(job.id) }) })
    return route.fallback()
  })
  await page.route('**/api/v1/saved-jobs/*', route => {
    if (!authorized(route)) return route.fulfill({ status: 403 })
    const id = new URL(route.request().url()).pathname.split('/').at(-1)!
    if (route.request().method() === 'PUT') bookmarks.add(id)
    else bookmarks.delete(id)
    return route.fulfill({ json: envelope({ saved: bookmarks.has(id), can_subscribe: false }) })
  })
  await page.route('**/api/v1/jobs/*/history', route => route.fulfill({ json: envelope({
    versions: [{ id: previous, version: 1, fetched_at: platform.first_seen_at, source_url: platform.source_url }],
    changes: [{ change_type: 'content_changed', detected_at: platform.last_verified_at, old_snapshot_id: previous,
      new_snapshot_id: platform.current_snapshot_id,
      diff_summary: { requirements: { before: ['掌握 SQL'], after: platform.requirements } } }],
  }) }))
  await page.route('**/api/v1/jobs/*/snapshots/*', route => route.fulfill({ json: envelope({
    id: previous, version: 1, fetched_at: platform.first_seen_at, source_url: platform.source_url,
    description: '旧版 JD 正文', responsibilities: ['建设数据平台'], requirements: ['掌握 SQL'],
  }) }))
  await page.route('**/api/v1/job-imports', route => {
    const { source_url, text } = route.request().postDataJSON()
    if (route.request().headers()['x-csrf-token'] !== demoAccount.csrf_token) {
      return route.fulfill({ status: 403 })
    }
    if (source_url || !text) return route.fulfill({ status: 422, json: {
      error: { code: 'JOB_LINK_UNAVAILABLE', message: '无法读取链接', request_id: 'jobs-test' },
    } })
    importedJob = true
    return route.fulfill({ status: 201, json: envelope(imported) })
  })
  await page.route('**/api/v1/saved-searches', route => {
    if (route.request().headers()['x-csrf-token'] !== demoAccount.csrf_token) {
      return route.fulfill({ status: 403 })
    }
    if (route.request().method() === 'POST') {
      const body: Schemas['SaveJobSearch'] = route.request().postDataJSON()
      saved = { id: savedId, name: body.name, filters: body.filters, created_at: platform.first_seen_at }
      return route.fulfill({ status: 201, json: envelope(saved) })
    }
    return route.fulfill({ json: envelope({ items: saved ? [saved] : [] }) })
  })
  await page.route(`**/api/v1/saved-searches/${savedId}`, route => {
    if (route.request().method() !== 'DELETE') return route.fulfill({ status: 405 })
    saved = undefined
    return route.fulfill({ json: envelope({ status: 'deleted' }) })
  })
}

test('recommended view selects the first job and shows verified source, evidence and history', async ({ page }) => {
  await installJobsApi(page)
  await page.goto('/jobs')
  const list = page.getByRole('region', { name: '推荐结果' })
  const detail = page.getByRole('region', { name: '岗位详情' })
  await expect(list.getByRole('button', { name: /平台工程师/ })).toHaveAttribute('aria-pressed', 'true')
  const source = detail.getByRole('link', { name: /岗位来源页/ })
  await expect(source).toHaveAttribute('href', 'https://careers.example.com/jobs/123-platform')
  const listBox = await list.boundingBox()
  const detailBox = await detail.boundingBox()
  expect(listBox && detailBox && listBox.x + listBox.width <= detailBox.x).toBe(true)
  await expect(detail.getByText(/请在投递前核对/)).toBeVisible()
  await expect(detail.getByText('建设可观测平台')).toBeVisible()
  await expect(detail.getByRole('link', { name: '官方投递' })).toHaveCount(0)
  await detail.getByRole('button', { name: '查看完整 JD' }).click()
  await expect(detail.getByRole('tab', { name: 'JD 原文与快照' })).toHaveAttribute('aria-selected', 'true')
  await expect(detail.getByText('历经多版本的原始平台 JD。')).toBeVisible()
  await detail.getByText('字段证据', { exact: true }).click()
  await expect(detail.locator('blockquote')).toHaveText('具备 Python 开发经验')
  await detail.getByText('版本与变更', { exact: true }).click()
  await expect(detail.getByText('掌握 SQL')).toBeVisible()
  await detail.getByRole('button', { name: /第 1 版/ }).click()
  await expect(detail.getByText('旧版 JD 正文')).toBeVisible()
  await list.getByRole('button', { name: /数据工程师/ }).click()
  await expect(detail.getByRole('heading', { name: '数据工程师' })).toBeVisible()
  await expect(detail.getByRole('link', { name: '官方投递' })).toHaveAttribute('href', 'https://careers.example.com/apply')
  await expect(detail.getByText('旧版 JD 正文')).toHaveCount(0)
  await page.setViewportSize({ width: 375, height: 740 })
  const mobileList = await list.boundingBox()
  const mobileDetail = await detail.boundingBox()
  expect(mobileList && mobileDetail && mobileList.y + mobileList.height <= mobileDetail.y).toBe(true)
})

test('keeps bookmarks in sync across job views, detail and reload', async ({ page }) => {
  await installJobsApi(page, true)
  await page.goto('/jobs')
  const detail = page.getByRole('region', { name: '岗位详情' })
  const list = page.getByRole('region', { name: '推荐结果' })
  await expect(detail.getByRole('button', { name: '收藏岗位' })).toBeVisible()
  await list.getByRole('button', { name: '收藏岗位 平台工程师' }).click()
  await expect(detail.getByRole('button', { name: '已收藏' })).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByRole('link', { name: '我的收藏' })).toHaveAttribute('href', '/applications?tab=saved')
  await page.reload()
  await expect(detail.getByRole('button', { name: '已收藏' })).toBeVisible()
  await detail.getByRole('button', { name: '已收藏' }).click()
  await expect(list.getByRole('button', { name: '收藏岗位 平台工程师' })).toHaveAttribute('aria-pressed', 'false')
  await page.getByRole('button', { name: '全部岗位' }).click()
  await expect(page.getByRole('region', { name: '全部结果' }).getByRole('button', { name: '收藏岗位 平台工程师' })).toBeVisible()
})

test('administrator can mark selected rows and check all source links in batches', async ({ page }) => {
  await installJobsApi(page, true)
  await page.route('**/api/v1/me', route => route.fulfill({ json: envelope({ ...demoAccount, role: 'admin' }) }))
  const submissions: Schemas['JobVerification'][] = []
  await page.route('**/api/v1/admin/job-verifications', route => {
    expect(route.request().headers()['x-csrf-token']).toBe(demoAccount.csrf_token)
    const body: Schemas['JobVerification'] = route.request().postDataJSON()
    submissions.push(body)
    return route.fulfill({ json: envelope({
      items: body.job_ids.map(job_id => ({ job_id, status: 'verified' })),
    }) })
  })
  await page.goto('/jobs')
  await page.getByRole('button', { name: '全部岗位', exact: true }).click()
  await page.getByLabel('选择 平台工程师', { exact: true }).check()
  await page.getByRole('button', { name: '标注已核验', exact: true }).click()
  await expect(page.getByText('核验完成，1 个已核验开放，0 个需复核。')).toBeVisible()
  expect(submissions[0]).toEqual({ job_ids: [platform.id], mode: 'mark' })
  await page.getByRole('button', { name: '一键核验全部链接' }).click()
  await expect(page.getByText('核验完成，2 个已核验开放，0 个需复核。')).toBeVisible()
  expect(submissions[1]).toEqual({ job_ids: [platform.id, dataJob.id], mode: 'check' })
})

test('research citation opens the selected historical snapshot', async ({ page }) => {
  await installJobsApi(page, true)
  await page.goto(`/jobs?job=${platform.id}&snapshot=${previous}`)
  const detail = page.getByRole('region', { name: '岗位详情' })
  const version = detail.getByRole('region', { name: '第 1 版快照' })
  await expect(detail.getByRole('heading', { name: '平台工程师' })).toBeVisible()
  await expect(version.getByText('旧版 JD 正文')).toBeVisible()
  await expect(detail.getByRole('link', { name: '解读这条 JD' })).toHaveAttribute('href', `/research?job=${platform.id}&mode=quick`)
})

test('match detail shows project evidence and a missing skill separately', async ({ page }) => {
  await installJobsApi(page, true)
  const result: Schemas['MatchResult'] = {
    id: savedId, job_id: platform.id, snapshot_id: previous, profile_version: 2,
    eligibility: 'unknown', match_score: 50, model_version: 'rules-v2',
    calculated_at: platform.first_seen_at,
    reasons: [{ field: 'education_level', label: '学历', status: 'unknown',
      jd_excerpt: '本科及以上', profile_evidence: null }],
    skills: [
      { name: 'Python', source: null, jd_excerpt: '具备 Python 开发经验',
        experience_evidence: { organization: '订单平台', excerpt: '使用 Python 搭建内部服务。' } },
      { name: 'PostgreSQL', source: null, jd_excerpt: '熟悉 PostgreSQL' },
    ],
    skill_gaps: ['PostgreSQL'],
  }
  await page.route(`**/api/v1/jobs/${platform.id}/match`, route => {
    expect(route.request().headers()['x-csrf-token']).toBe(demoAccount.csrf_token)
    return route.fulfill({ json: envelope(route.request().method() === 'GET' ? { items: [] } : result) })
  })
  await page.goto('/jobs')
  const match = page.getByRole('region', { name: '岗位匹配' })
  await expect(match.getByRole('row').filter({ hasText: /学历.*本科及以上.*信息不足/ })).toBeVisible()
  await expect(match.getByText('50%')).toBeVisible()
  await expect(match.getByText('档案经历 订单平台 · 使用 Python 搭建内部服务。')).toBeVisible()
  await expect(match.getByRole('listitem').filter({ hasText: /PostgreSQL.*档案暂无记录/ })).toBeVisible()
})

test('switch to all jobs retains filters and mobile details fit the viewport', async ({ page }) => {
  await installJobsApi(page)
  await page.goto('/jobs')
  await page.getByLabel('城市', { exact: true }).selectOption('上海')
  await expect(page.getByRole('combobox', { name: '公司', exact: true })).toBeVisible()
  await page.getByRole('combobox', { name: '学历', exact: true }).selectOption({ label: '本科' })
  await page.getByRole('button', { name: '全部岗位', exact: true }).click()
  const all = page.getByRole('region', { name: '全部结果' })
  await expect(all.getByText('数据工程师')).toBeVisible()
  await expect(all.getByText('平台工程师')).toHaveCount(0)
  await expect(all.getByText('PostgreSQL')).toBeVisible()
  await expect(all.getByText(/本科/)).toBeVisible()
  const sort = page.getByRole('combobox', { name: '排序' })
  const sortedRequest = page.waitForRequest(request => {
    const url = new URL(request.url())
    return url.pathname === '/api/v1/jobs' && url.searchParams.get('sort') === 'verified'
      && url.searchParams.get('view') === 'all' && url.searchParams.get('city') === '上海'
  })
  await sort.selectOption('verified')
  await sortedRequest
  await page.getByRole('button', { name: '推荐岗位', exact: true }).click()
  await expect(sort).toHaveValue('relevance')
  await page.getByRole('button', { name: '全部岗位', exact: true }).click()
  await expect(sort).toHaveValue('verified')
  await page.setViewportSize({ width: 320, height: 740 })
  await all.getByRole('button', { name: '数据工程师', exact: true }).click()
  const modal = page.getByRole('dialog', { name: '岗位详情弹窗' })
  await expect(modal).toBeVisible()
  await expect(modal.getByRole('heading', { name: '数据工程师' })).toBeVisible()
  await expect(modal.locator('.job-company')).toContainText('上海')
  await modal.getByRole('button', { name: '关闭详情' }).click()
  await expect(modal).toHaveCount(0)
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320)
})

test('city and company dropdowns submit together and reset across job views', async ({ page }) => {
  await installJobsApi(page)
  await page.goto('/jobs')
  const city = page.getByRole('combobox', { name: '城市', exact: true })
  await expect(city.locator('option')).toHaveText(['全部城市', '北京', '上海', '广州', '深圳', '杭州'])
  await expect(page.getByRole('combobox', { name: '招聘类型', exact: true })).toHaveCount(0)
  await city.selectOption('深圳')
  await expect(page.getByRole('button', { name: '更多筛选', exact: true })).toHaveCount(0)
  const company = page.getByRole('combobox', { name: '公司', exact: true })
  const filtered = page.waitForRequest(request => {
    const url = new URL(request.url())
    return url.pathname === '/api/v1/jobs' && url.searchParams.get('city') === '深圳'
      && url.searchParams.get('company') === '腾讯'
  })
  await company.selectOption('腾讯')
  await filtered
  await page.getByRole('button', { name: '全部岗位', exact: true }).click()
  await expect(city).toHaveValue('深圳')
  await expect(company).toHaveValue('腾讯')
  const reset = page.waitForRequest(request => {
    const url = new URL(request.url())
    return url.pathname === '/api/v1/jobs' && !url.searchParams.has('city') && !url.searchParams.has('company')
  })
  await page.getByRole('button', { name: '重置筛选', exact: true }).click()
  await reset
  await expect(city.locator('option:checked')).toHaveText('全部城市')
})

test('profile changes trigger a fresh match while retaining historical versions', async ({ page }) => {
  await installJobsApi(page, true)
  const oldMatch: Schemas['MatchResult'] = {
    id: savedId, job_id: platform.id, snapshot_id: platform.current_snapshot_id,
    profile_version: 1, eligibility: 'unknown', match_score: 20, model_version: 'rules-v2',
    calculated_at: platform.first_seen_at, reasons: [], skills: [], skill_gaps: [],
  }
  let analyses = 0
  await page.route('**/api/v1/profile', route => route.fulfill({
    json: envelope({ profile_version: 2 }),
  }))
  await page.route(`**/api/v1/jobs/${platform.id}/match`, route => {
    if (route.request().method() === 'POST') {
      analyses++
      return route.fulfill({ json: envelope({ ...oldMatch, profile_version: 2, match_score: 75 }) })
    }
    return route.fulfill({ json: envelope({ items: [oldMatch] }) })
  })
  await page.goto('/jobs')
  const match = page.getByRole('region', { name: '岗位匹配' })
  await expect(match.getByText('75%')).toBeVisible()
  expect(analyses).toBe(1)
  await expect(match.getByText('20%')).toHaveCount(0)
  await match.getByRole('button', { name: '匹配历史' }).click()
  await match.getByRole('button', { name: /档案 v1/ }).click()
  await expect(match.getByText('20%')).toBeVisible()
})

test('guest can retry, use keyword fallback, clear empty filters and reach login', async ({ page }) => {
  await installJobsApi(page)
  const unavailable = '**/api/v1/jobs?*'
  const fail = (route: Route) =>
    route.fulfill({ status: 503, json: { error: { code: 'UNAVAILABLE', message: '服务不可用', request_id: 'jobs-test' } } })
  await page.route(unavailable, fail)
  await page.goto('/jobs')
  await expect(page.getByText(/岗位加载失败/)).toBeVisible()
  await page.unroute(unavailable, fail)
  await page.getByRole('button', { name: '重试加载岗位' }).click()
  await expect(page.getByRole('button', { name: /平台工程师/ })).toBeVisible()
  await page.getByRole('searchbox', { name: '搜索岗位' }).fill('不存在的职位')
  await page.getByRole('button', { name: '搜索', exact: true }).click()
  await expect(page.getByText(/仅使用关键词搜索/)).toBeVisible()
  await expect(page.getByText('未找到符合条件的岗位')).toBeVisible()
  await page.getByRole('button', { name: '重置筛选' }).click()
  await expect(page.getByRole('button', { name: /平台工程师/ })).toBeVisible()
  await page.getByRole('link', { name: '登录后导入 JD' }).click()
  await expect(page).toHaveURL(url => url.pathname === '/login' && url.searchParams.get('next') === '/jobs')
  await page.getByLabel('用户名或邮箱', { exact: true }).fill(demoAccount.email!)
  await page.getByLabel('密码', { exact: true }).fill('local-browser-test-password')
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await expect(page).toHaveURL(url => url.pathname === '/jobs')
  await expect(page.getByRole('button', { name: '导入 JD' })).toBeVisible()
})

test('signed-in user can fall back to text, save filters and reuse them', async ({ page }) => {
  await installJobsApi(page, true)
  await page.goto('/jobs')
  await page.getByRole('button', { name: '导入 JD' }).click()
  await page.getByLabel('岗位链接').fill('https://jobs.example.com/platform')
  await page.getByRole('button', { name: '导入岗位' }).click()
  await expect(page.getByText(/粘贴 JD 原文重试/)).toBeVisible()
  await page.getByRole('button', { name: '改用文本导入' }).click()
  await page.getByRole('textbox', { name: 'JD 原文', exact: true }).fill('岗位名称：我的私有岗位\n岗位职责：建设可观测平台\n任职要求：Python 开发经验')
  await page.getByRole('button', { name: '导入岗位' }).click()
  await expect(page.getByRole('region', { name: '岗位详情' }).getByRole('heading', { name: '我的私有岗位' })).toBeVisible()
  await page.getByRole('tab', { name: 'JD 原文与快照' }).click()
  await expect(page.getByRole('heading', { name: '岗位收录文本快照 · 当前版本' })).toBeVisible()
  await page.getByRole('button', { name: '重置筛选' }).click()
  await page.getByLabel('城市', { exact: true }).selectOption('上海')
  await page.getByRole('button', { name: '搜索', exact: true }).click()
  await page.getByRole('button', { name: '保存搜索' }).click()
  await page.getByLabel('搜索名称').fill('上海岗位')
  await page.getByRole('button', { name: '保存', exact: true }).click()
  await page.getByRole('button', { name: '重置筛选' }).click()
  await page.getByRole('button', { name: '上海岗位', exact: true }).click()
  await expect(page.getByLabel('城市', { exact: true })).toHaveValue('上海')
  await expect(page.getByRole('button', { name: /^数据工程师/ })).toBeVisible()
  await page.getByRole('button', { name: '删除上海岗位' }).click()
  await expect(page.getByRole('button', { name: '上海岗位', exact: true })).toHaveCount(0)
  await page.getByLabel('城市', { exact: true }).selectOption({ label: '全部城市' })
  await page.getByRole('button', { name: '搜索', exact: true }).click()
  await page.getByRole('button', { name: '已收录岗位', exact: true }).click()
  await expect(page.getByRole('button', { name: '已收录岗位', exact: true })).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByRole('button', { name: /^我的私有岗位/ })).toBeVisible()
  await page.getByRole('button', { name: '退出登录' }).click()
  await expect(page.getByRole('button', { name: '已收录岗位', exact: true })).toHaveCount(0)
  await expect(page.getByRole('button', { name: /我的私有岗位/ })).toHaveCount(0)
  await expect(page.getByRole('region', { name: '岗位详情' }).getByRole('heading', { name: '平台工程师' })).toBeVisible()
})

test('pagination preserves search and focuses the new results', async ({ page }) => {
  await installJobsApi(page)
  await page.route('**/api/v1/jobs?*', route => {
    const query = new URL(route.request().url()).searchParams
    if (query.get('q') !== '工程师') return route.fallback()
    const pageNumber = Number(query.get('page'))
    return route.fulfill({ json: envelope({
      items: [pageNumber === 1 ? platform : dataJob], total: 21, page: pageNumber, page_size: 20,
      semantic_status: 'active',
    }) })
  })
  await page.goto('/jobs')
  await page.getByRole('searchbox', { name: '搜索岗位' }).fill('工程师')
  await page.getByRole('button', { name: '搜索', exact: true }).click()
  await expect(page.getByRole('button', { name: '上一页' })).toBeDisabled()
  await page.getByRole('button', { name: '下一页' }).click()
  await expect(page.getByText('第 2 / 2 页')).toBeVisible()
  await expect(page.getByRole('button', { name: '下一页' })).toBeDisabled()
  await expect(page.getByRole('region', { name: '推荐结果' })).toBeFocused()
  await expect(page.getByRole('region', { name: '岗位详情' }).getByRole('heading', { name: '数据工程师' })).toBeVisible()
})

test('recommended pages request five jobs and show explainable indicators and mutation toast', async ({ page }) => {
  await installJobsApi(page, true)
  const requests: URL[] = []
  await page.route('**/api/v1/jobs?*', route => {
    const url = new URL(route.request().url())
    requests.push(url)
    const currentPage = Number(url.searchParams.get('page'))
    const size = Number(url.searchParams.get('page_size'))
    const items = Array.from({ length: currentPage === 1 ? size : 1 }, (_, index) => ({
      ...platform, id: currentPage === 1 && index === 0 ? platform.id : `00000000-0000-4000-8000-${String(currentPage * 10 + index).padStart(12, '0')}`,
      title: `测试岗位 ${currentPage}-${index}`,
    }))
    return route.fulfill({ json: envelope({ items, total: 6, page: currentPage, page_size: size, semantic_status: 'not_requested' }) })
  })
  await page.goto('/jobs')
  await expect(page.locator('.recommended-row')).toHaveCount(5)
  expect(requests.at(-1)?.searchParams.get('page_size')).toBe('5')
  const indicators = page.getByRole('region', { name: '推荐指数评估' })
  await expect(indicators.getByText('综合推荐指数')).toBeVisible()
  await expect(indicators.getByText('薪资未披露，不计分。')).toBeVisible()
  await page.getByRole('button', { name: `收藏岗位 测试岗位 1-0`, exact: true }).click()
  await expect(page.getByLabel('操作提示').getByText('已收藏岗位', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '下一页', exact: true }).click()
  await expect(page.locator('.recommended-row')).toHaveCount(1)
  expect(requests.at(-1)?.searchParams.get('page')).toBe('2')
})

test('switching the bottom recommended job keeps the document and viewport stable while loading', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 })
  await installJobsApi(page)
  const jobs = Array.from({ length: 5 }, (_, index) => ({
    ...platform, id: `00000000-0000-4000-8000-${String(index).padStart(12, '0')}`, title: `稳定布局岗位 ${index}`,
    description_summary: '负责后端系统设计与研发，保障服务可靠运行。',
  }))
  let release: () => void = () => {}
  const pending = new Promise<void>(resolve => { release = resolve })
  await page.route('**/api/v1/jobs?*', route => route.fulfill({ json: envelope({
    items: jobs, total: 5, page: 1, page_size: 5, semantic_status: 'not_requested',
  }) }))
  await page.route(/\/api\/v1\/jobs\/[0-9a-f-]{36}$/, async route => {
    const job = jobs.find(item => route.request().url().endsWith(item.id))!
    if (job === jobs[4]) await pending
    await route.fulfill({ json: envelope({ ...job,
      responsibilities: Array.from({ length: job === jobs[0] ? 35 : 1 }, () => '建设稳定可靠的后端服务与监控体系'),
    }) })
  })
  await page.goto('/jobs')
  const detail = page.getByRole('region', { name: '岗位详情', exact: true })
  await expect(detail.getByRole('heading', { name: jobs[0]!.title })).toBeVisible()
  await expect(page.getByText('发现适合你的下一站', { exact: true })).toHaveCount(0)
  await expect(page.getByRole('heading', { name: '推荐列表', exact: true })).toHaveCount(0)
  const firstTop = await page.locator('.recommended-row').first().evaluate(el => el.getBoundingClientRect().top)
  const detailTop = await page.locator('.job-detail-container').evaluate(el => el.getBoundingClientRect().top)
  expect(Math.abs(firstTop - detailTop)).toBeLessThan(2)
  const last = page.locator('.recommended-card').last()
  await last.scrollIntoViewIfNeeded()
  const position = () => page.evaluate(() => ({ y: scrollY, height: document.documentElement.scrollHeight }))
  const before = await position()
  await last.click()
  await expect(detail).toHaveAttribute('aria-busy', 'true')
  const during = await position()
  expect(Math.abs(during.y - before.y)).toBeLessThan(2)
  expect(during.height).toBe(before.height)
  await expect(page.locator('.detail-pending')).toHaveAttribute('inert', '')
  release()
  await expect(detail.getByRole('heading', { name: jobs[4]!.title })).toBeVisible()
  const after = await position()
  expect(Math.abs(after.y - before.y)).toBeLessThan(2)
  expect(after.height).toBe(before.height)
  expect(await page.locator('.job-detail-container').evaluate(el => el.scrollTop)).toBe(0)
})

test('recruitment category replaces scope and applies all three campus categories immediately', async ({ page }) => {
  await installJobsApi(page, true)
  const types = ['campus', 'daily_internship', 'conversion_internship'] as const
  const labels = ['应届生正式岗', '日常实习', '转正实习']
  await page.route('**/api/v1/jobs?*', route => {
    const url = new URL(route.request().url())
    const category = url.searchParams.get('recruitment_category')
    const items = types.map((type, i) => ({ ...platform, employment_type: type, title: labels[i]! }))
      .filter(item => !category || item.employment_type === category)
    return route.fulfill({ json: envelope({ items, total: items.length, page: 1, page_size: 5, semantic_status: 'not_requested' }) })
  })
  await page.goto('/jobs')
  await expect(page.getByRole('combobox', { name: '岗位范围', exact: true })).toHaveCount(0)
  const category = page.getByRole('combobox', { name: '招聘类别', exact: true })
  await expect(category.locator('option')).toHaveText(['全部招聘类别', ...labels])
  for (const [index, type] of types.entries()) {
    const request = page.waitForResponse(r => r.url().includes('/api/v1/jobs?') && new URL(r.url()).searchParams.get('recruitment_category') === type)
    await category.selectOption(type)
    await request
    await expect(page.locator('.recommended-row')).toHaveCount(1)
    await expect(page.locator('.recommended-card')).toContainText(labels[index]!)
  }
})
