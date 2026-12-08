/* global structuredClone */
import { setTimeout as sleep } from 'node:timers/promises'
import { jobCandidate } from './china-job-rules.mjs'

// Read only the anonymous lists used by the official sites. Never log replay headers.
export function adaptLargeEmployer(company, item) {
  if (company === '字节跳动') return jobCandidate(company, item.title,
    (item.city_list?.length ? item.city_list : [item.city_info]).filter(Boolean).map(x => x.name).join('、'),
    `https://jobs.bytedance.com/experienced/position/${item.id}/detail`, item.description, item.requirement, item.job_category?.name)
  if (company === '华为') return jobCandidate(company, item.jobName, item.workPlace,
    `https://career.huawei.com/cn/job-details?advertisementId=${item.advertisementId}`, item.mainBusiness, item.jobRequire, item.jobFamilyName)
  if (company === '美团') return jobCandidate(company, item.name, (item.cityList || []).map(x => x.name).join('、'),
    `https://zhaopin.meituan.com/web/position/detail?jobUnionId=${item.jobUnionId}`, item.jobDuty, item.jobRequirement, item.jobFamily)
  if (company === '京东') {
    // Public detail route used by the official homepage; application alone needs login.
    return jobCandidate(company, item.positionNameOpen, item.workCity,
      `https://zhaopin.jd.com/web/job-info-detail?requementId=${item.requirementId}`,
      item.workContent, item.qualification, '', item.formatPublishTime)
  }
  throw new Error('Unsupported official employer')
}

const configs = {
  字节跳动: ['https://jobs.bytedance.com/experienced/position', '/search/job/posts'],
  华为: ['https://career.huawei.com/cn/social-recruitment-job-list', '/getJobPage'],
  美团: ['https://zhaopin.meituan.com/web/position', '/getJobList'],
  京东: ['https://zhaopin.jd.com/web/job/job_info_list/3', '/web/job/job_list'],
}
export async function collectLargeEmployer(page, company, limit) {
  const [home, endpoint] = configs[company]
  const response = page.waitForResponse(async r => r.url().includes(endpoint) && r.request().method() === 'POST'
    && r.ok() && await r.json().then(body => Array.isArray(body) || !!(body.data?.job_post_list || body.data?.result || body.data?.list)).catch(() => false), { timeout: 20000 })
  await page.goto(home, { waitUntil: 'domcontentloaded', timeout: 25000 })
  const seed = await response
  const headers = await seed.request().allHeaders()
  for (const key of Object.keys(headers)) {
    if (key.startsWith(':') || ['host', 'content-length', 'connection', 'accept-encoding'].includes(key)) delete headers[key]
  }
  const rows = new Map(), seenPages = new Set()
  const add = items => {
    for (const item of items) {
      const row = adaptLargeEmployer(company, item)
      if (row && rows.size < limit) rows.set(row.source_url, row)
    }
  }
  if (company === '京东') {
    // Search technical families rather than spending the budget on retail vacancies.
    for (const keyword of ['开发', '算法', '测试', '架构', '运维', '数据']) {
      for (let index = 1; index <= 10 && rows.size < limit; index++) {
        const form = { pageIndex: String(index), pageSize: '50', workCityJson: '[]',
          jobTypeJson: '[]', jobSearch: keyword, depTypeJson: '[]' }
        const r = await page.request.post(seed.url(), { form, headers, timeout: 15000 })
        if (!r.ok()) throw new Error(`京东公开列表 HTTP ${r.status()}`)
        const items = await r.json()
        if (!Array.isArray(items)) throw new Error('京东公开列表格式发生变化')
        add(items)
        if (items.length < 50) break
        await sleep(350)
      }
      if (rows.size >= limit) break
    }
    return [...rows.values()]
  }
  const original = seed.request().postDataJSON()
  let current = seed
  // First page and later pages use identical sizes; do not skip rows 11–50.
  for (let index = 1; index <= 100 && rows.size < limit; index++) {
    let body
    if (company === '字节跳动') {
      if (index > 1) {
        const next = page.locator('.atsx-pagination-next')
        if (await next.getAttribute('aria-disabled') === 'true') break
        const response = page.waitForResponse(async r => r.url().includes(endpoint) && r.request().method() === 'POST'
          && r.request().postDataJSON().offset === (index - 1) * original.limit
          && await r.json().then(body => Array.isArray(body.data?.job_post_list)).catch(() => false), { timeout: 15000 })
        // Dispatch the site's own pagination handler; it signs its normal request.
        await next.dispatchEvent('click')
        current = await response
      }
      body = await current.json()
      if (body.code !== 0) throw new Error('字节公开列表请求未成功，停止采集')
    } else {
      const request = structuredClone(original)
      if (company === '华为') { request.curPage = index; request.pageSize = 50 }
      else request.page = { pageNo: index, pageSize: 50 }
      const r = await page.request.post(seed.url(), { data: request, headers, timeout: 15000 })
      if (!r.ok()) throw new Error(`官方列表 HTTP ${r.status()}`)
      body = await r.json()
      if (company === '华为' ? body.status !== 'SUCCESS' : body.status !== 1) {
        throw new Error('官方列表请求未成功，停止采集')
      }
    }
    const items = body.data?.job_post_list || body.data?.result || body.data?.list
    if (!Array.isArray(items)) throw new Error('官方列表格式发生变化')
    if (!items.length) break
    const fingerprint = items.map(x => x.id || x.advertisementId || x.jobUnionId).join(',')
    if (seenPages.has(fingerprint)) break
    seenPages.add(fingerprint)
    add(items)
    if (index % 10 === 0) console.log(JSON.stringify({ company, pages_read: index, candidates: rows.size }))
    await sleep(500)
  }
  return [...rows.values()]
}
