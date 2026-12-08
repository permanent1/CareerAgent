/* global document, DOMParser */
import { chromium, request } from 'playwright'
import { existsSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { setTimeout as sleep } from 'node:timers/promises'

const env = fileURLToPath(new URL('../../.env', import.meta.url))
if (existsSync(env)) process.loadEnvFile(env)
const local = process.env.CAREERAGENT_PRIVATE_URL || 'http://127.0.0.1:5181'
const api = await request.newContext({ baseURL: local })
const browser = await chromium.launch()
const failures = []
let enriched = 0
let checked = 0
try {
  const authenticate = () => api.post('/api/v1/auth/login', {
    headers: { Origin: local },
    data: { email: 'admin', password: process.env.DEV_ADMIN_PASSWORD },
  })
  let login = await authenticate()
  for (let retry = 0; login.status() === 429 && retry < 3; retry++) {
    console.log('登录频率限制生效，60 秒后重试。')
    await sleep(60000)
    login = await authenticate()
  }
  if (!login.ok()) throw new Error('管理员登录失败')
  const { data: account } = await login.json()
  const headers = { Origin: local, 'X-CSRF-Token': account.csrf_token }
  const jobs = []
  for (let page = 1; ; page++) {
    const response = await api.get('/api/v1/jobs', { headers, params: { view: 'all', page_size: 50, page } })
    const { data } = await response.json()
    jobs.push(...data.items)
    if (page * 50 >= data.total) break
  }
  let cursor = 0
  async function worker() {
    const page = await browser.newPage()
    try {
      for (;;) {
        const job = jobs[cursor++]
        if (!job) break
        if (process.env.CAREERAGENT_ENRICH_COMPANY && job.company_name !== process.env.CAREERAGENT_ENRICH_COMPANY) continue
        if (!job.source_url) continue
        try {
          const detail = await (await api.get('/api/v1/jobs/' + job.id, { headers })).json()
          if (!/官网岗位列表采集|官网资料摘要/.test(detail.data.description) &&
              detail.data.responsibilities.length && detail.data.requirements.length) continue
          let text = ''
          if (new URL(job.source_url).hostname === 'talent.baidu.com') {
            const response = await api.get(job.source_url.split('#')[0], { timeout: 15000 })
            const html = await response.text()
            const payload = /"listDetailData":(\[.*?\])\s*,\s*"/s.exec(html)?.[1]
            const posting = payload && JSON.parse(payload).find(item => item.name === job.title)
            if (!response.ok() || !posting?.workContent || !posting?.serviceCondition) throw new Error('未找到百度岗位正文')
            text = '岗位职责\n' + posting.workContent + '\n任职要求\n' + posting.serviceCondition
            text = await page.evaluate(value => new DOMParser().parseFromString(value.replace(/<br\s*\/?>/gi, '\n').replace(/<\/p>/gi, '\n'), 'text/html').body.textContent, text)
          } else if (new URL(job.source_url).hostname === 'career.huawei.com') {
            const response = page.waitForResponse(item => item.url().includes('/getPositionIntentionList'), { timeout: 12000 })
            await page.goto(job.source_url, { waitUntil: 'domcontentloaded', timeout: 20000 })
            const posting = await (await response).json()
            if (posting.status !== 'SUCCESS' || !posting.data?.length) throw new Error('未找到岗位方向正文')
            text = posting.data.map(item => '岗位方向：' + item.positionIntention + '\n岗位职责\n' + item.jobResponsibilities + '\n任职要求\n' + item.jobDemand).join('\n\n')
            text = await page.evaluate(value => new DOMParser().parseFromString(value.replace(/<br\s*\/?>/gi, '\n'), 'text/html').body.textContent, text)
          } else {
            const response = await page.goto(job.source_url, { waitUntil: 'domcontentloaded', timeout: 20000 })
            if (response && response.status() >= 400) throw new Error('HTTP ' + response.status())
            await page.waitForFunction(() => /工作职责|岗位职责|职位描述|岗位描述/.test(document.body.innerText), undefined, { timeout: 8000 }).catch(() => {})
            const dismiss = page.getByText('稍后再说', { exact: true })
            if (await dismiss.isVisible()) await dismiss.click()
            await page.waitForFunction(() => /工作职责|岗位职责|职位描述|岗位描述/.test(document.body.innerText), undefined, { timeout: 5000 })
            await page.waitForFunction(() => {
              const body = document.body.innerText
              return body.length > 700 && /任职资格|任职要求|岗位要求|职位要求|核心要求|岗位通用要求/.test(body)
            }, undefined, { timeout: 6000 }).catch(() => {})
            text = await page.locator('body').innerText()
          }
          const start = text.search(/(?:【|\n|^)(?:工作职责|岗位职责|职位描述|岗位描述)/)
          if (start < 0) throw new Error('未找到正文')
          let body = text.slice(start).trim()
          const end = body.search(/\n(?:职位信息|相关岗位|你可能有兴趣的职位|社区精选|立即投递|投递简历|一起成长|构建万物互联|联系电话|©|Copyright)/)
          if (end > 0) body = body.slice(0, end).trim()
          if (body.length < 100 || !/任职资格|任职要求|岗位要求|职位要求|核心要求|岗位通用要求/.test(body)) throw new Error('详情正文不完整')
          body = body.replace(/【(?:工作职责|岗位职责)】|^(?:职位描述|岗位描述|工作职责)[：:]?$/gm, '岗位职责')
            .replace(/【(?:岗位要求|核心要求|岗位通用要求|方向要求)】|^(?:任职资格|职位要求)[：:]?$/gm, '任职要求')
          const result = await api.post('/api/v1/job-imports', {
            headers,
            data: { source_url: job.source_url, text: body, title: job.title, company_name: job.company_name, location_text: job.location_text },
          })
          if (!result.ok()) throw new Error('保存 HTTP ' + result.status())
          const updated = (await result.json()).data
          if (updated.id !== job.id) throw new Error('岗位标识发生变化')
          enriched++
        } catch (error) {
          failures.push({ id: job.id, title: job.title, error: error.message })
        }
        checked++
        if (checked % 20 === 0) console.log(JSON.stringify({ checked, enriched, failed: failures.length }))
      }
    } finally { await page.close() }
  }
  await Promise.all(Array.from({ length: 4 }, worker))
  console.log(JSON.stringify({ checked, enriched, failures }))
} finally {
  await browser.close()
  await api.dispose()
}
