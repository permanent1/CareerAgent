/* global document, fetch, AbortSignal */
import { chromium, request } from 'playwright'
import { existsSync } from 'node:fs'
import { setTimeout as sleep } from 'node:timers/promises'
import { fileURLToPath } from 'node:url'
import { execFile } from 'node:child_process'
import { promisify } from 'node:util'

const env = fileURLToPath(new URL('../../.env', import.meta.url))
if (existsSync(env)) process.loadEnvFile(env)
const local = new URL(process.env.CAREERAGENT_PRIVATE_URL || 'http://127.0.0.1:5181')
if (local.protocol !== 'http:' || local.hostname !== '127.0.0.1') {
  throw new Error('私人采集只连接本机开发服务。')
}
const password = process.env.DEV_ADMIN_PASSWORD
if (!password) throw new Error('请在本机环境中配置开发管理员密码。')

const technical = /研发|开发|算法|架构|工程师|测试|前端|后端|运维|数据科学|数据策略|机器学习|系统软件|编译器|研究员|SRE|Infra|Agent|Harness/i
const excluded = /销售|市场运营|产品经理|视觉设计|人事|财务|行政|法务/
const mainland = /^(北京|上海|天津|重庆|深圳|广州|杭州|南京|成都|武汉|西安|苏州|长沙|济南|合肥|东莞|乌兰察布|郑州|厦门|福州|珠海|无锡|宁波|青岛|大连|沈阳|长春|哈尔滨|石家庄|南昌|昆明|贵阳|南宁|太原|兰州|海口|乌鲁木齐|呼和浩特|拉萨|银川|西宁|徐州|常州|南通|佛山|中山)市?(?:[东西南北]?[城山区区])?$/
const skills = ['Python', 'C++', 'Java', 'Go', 'Rust', 'JavaScript', 'TypeScript', 'SQL', 'PostgreSQL', 'MySQL', 'Redis', 'Kubernetes', 'Docker', 'Flink', 'Spark', 'Kafka', 'Linux', 'CUDA', 'PyTorch', 'TensorFlow', 'Vue', 'React', 'vLLM', 'RAG', 'MCP', 'Agent', 'Android', 'iOS']

function candidate(company, title, category, location, description, link, type) {
  if (!technical.test(title + category) || excluded.test(title)) return null
  const cities = location.split(/[、，,／/\s]+/).filter(Boolean)
  if (!cities.length || !cities.every(city => mainland.test(city))) return null
  const lower = description.toLowerCase()
  const keywords = skills.filter(skill => {
    const start = lower.indexOf(skill.toLowerCase())
    if (start < 0) return false
    return !/[a-z0-9]/.test(lower[start - 1] || '') &&
      !/[a-z0-9]/.test(lower[start + skill.length] || '')
  })
  return { company_name: company, title, location_text: cities.join('、'), link, type, category, keywords }
}

async function collectRed(browser, section) {
  const page = await browser.newPage()
  try {
    const url = `https://job.xiaohongshu.com/${section}/position`
    await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 15000 })
    const anchors = page.locator(`a[href*="/${section}/position/"]`)
    await anchors.first().waitFor({ timeout: 7000 })
    const found = []
    const seen = new Set()
    for (let number = 0; number < 5; number++) {
      const listings = await anchors.evaluateAll(nodes => nodes.map(node => [node.href, node.innerText.trim()]))
      for (const [link, content] of listings) {
        if (!new RegExp(`^https://job\\.xiaohongshu\\.com/${section}/position/\\d+$`).test(link) || seen.has(link)) continue
        seen.add(link)
        const lines = content.split('\n').map(line => line.trim())
        const campus = section === 'campus'
        const category = campus ? lines.slice(2, 5).filter(line => /方向/.test(line)).join('、') : lines[1]
        found.push(candidate('小红书', lines[0] || '', category || '', lines[campus ? 1 : 2] || '',
          content, link, campus ? '校招' : '社招'))
      }
      const next = page.locator('.ant-pagination-next:not(.ant-pagination-disabled) button').first()
      if (number === 4 || !await next.isVisible()) break
      const previous = await anchors.first().getAttribute('href')
      await next.click({ timeout: 5000 })
      try {
        await page.waitForFunction(({ previous, section }) =>
          document.querySelector(`a[href*="/${section}/position/"]`)?.getAttribute('href') !== previous,
        { previous, section }, { timeout: 5000 })
        await anchors.first().waitFor({ timeout: 5000 })
      } catch {
        break
      }
      await sleep(650)
    }
    return found.filter(Boolean)
  } finally { await page.close() }
}

async function collectDeepSeek(browser) {
  const page = await browser.newPage()
  try {
    await page.goto('https://talent.deepseek.com/', { waitUntil: 'domcontentloaded', timeout: 15000 })
    const anchors = page.locator('a[href*="#/job/"]')
    await anchors.first().waitFor({ timeout: 7000 })
    const listings = await anchors.evaluateAll(nodes => nodes.map(node => [node.href, node.innerText.trim()]))
    return listings.flatMap(([link, content]) => {
      if (!/^https:\/\/app\.mokahr\.com\/social-recruitment\/high-flyer\/140576#\/job\/[0-9a-f-]+$/.test(link)) return []
      const [title = '', category = '', city = ''] = content.split('\n')
      const item = candidate('深度求索（DeepSeek）', title, category, city, content, link, '')
      return item ? [item] : []
    })
  } finally { await page.close() }
}

async function collectBaidu(query, type) {
  const url = `https://talent.baidu.com/jobs/list?${query}`
  const response = await fetch(url, { signal: AbortSignal.timeout(12000) })
  if (!response.ok) throw new Error(`HTTP ${response.status}`)
  const html = await response.text()
  const payload = /"listDetailData":(\[.*?\])\s*,\s*"/s.exec(html)?.[1]
  if (!payload) throw new Error('岗位列表结构改变')
  return JSON.parse(payload).flatMap(item => {
    const title = item.name || ''
    const link = url + '#:~:text=' + encodeURIComponent(title)
    const description = [item.workContent, item.serviceCondition].join('\n')
    const row = candidate('百度', title, item.postType || '', item.workPlace || '', description, link, type)
    return row ? [{ ...row, updated: item.updateDate, full_text: '岗位职责\n' + item.workContent + '\n任职要求\n' + item.serviceCondition }] : []
  })
}

async function run() {
  const api = await request.newContext({ baseURL: local.origin, timeout: 10000 })
  try {
    const login = await api.post('/api/v1/auth/login', { data: { email: 'admin', password } })
    if (!login.ok()) throw new Error(`本机登录 HTTP ${login.status()}`)
    const headers = { 'X-CSRF-Token': (await login.json()).data.csrf_token, Origin: local.origin }
    const existing = new Map()
    const observed = new Set()
    const existingNames = new Map()
    for (let page = 1; ; page++) {
      const response = await api.get('/api/v1/jobs', {
        params: { scope: 'private', view: 'all', page, page_size: 50 }, headers,
      })
      if (!response.ok()) throw new Error(`私人岗位读取 HTTP ${response.status()}`)
      const data = (await response.json()).data
      for (const item of data.items) {
        existing.set(item.source_url, item.id)
        existingNames.set(item.company_name + ':' + item.title, item.id)
      }
      if (page * 50 >= data.total || !data.items.length) break
    }
    const browser = await chromium.launch()
    let results
    try {
      results = await Promise.allSettled([
        collectRed(browser, 'social'),
        collectRed(browser, 'campus'),
        collectDeepSeek(browser),
        collectBaidu('projectType=1&recruitType=GRADUATE', '校招'),
        collectBaidu('recruitType=INTERN', '实习'),
        collectBaidu('projectType=3&recruitType=GRADUATE', '校招'),
      ])
    } finally { await browser.close() }
    const count = {}
    const issues = []
    const stamp = new Date().toLocaleString('sv-SE', { timeZone: 'Asia/Shanghai' })
    const sources = ['小红书社招', '小红书校招', 'DeepSeek 官网', '百度校招', '百度实习', '百度 AIDU']
    const candidates = results.flatMap((response, index) => {
      if (response.status === 'fulfilled') return response.value
      issues.push(sources[index] + '岗位列表读取失败')
      return []
    })
    for (const { link, type, category, keywords, updated, full_text, ...item } of candidates) {
      const name = item.company_name + ':' + item.title
      if (existing.has(link)) {
        observed.add(existing.get(link))
        continue
      }
      if (existingNames.has(name)) {
        observed.add(existingNames.get(name))
        continue
      }
      const details = full_text || [
        '官网岗位列表采集。详细职责、任职资格和申请状态见来源链接。',
        `采集时间（北京时间）：${stamp}`,
        type && `招聘类型：${type}`,
        category && `职位方向：${category}`,
        updated && `官网更新日期：${updated}`,
        keywords.length && `公告提及的技术：${keywords.join('、')}`,
      ].filter(Boolean).join('\n')
      const response = await api.post('/api/v1/job-imports', {
        headers, data: { ...item, source_url: link, text: details },
      })
      if (!response.ok()) {
        issues.push(`${item.company_name} 导入 HTTP ${response.status()}`)
        continue
      }
      const imported = (await response.json()).data
      observed.add(imported.id)
      count[item.company_name] = (count[item.company_name] || 0) + 1
      existing.set(link, imported.id)
      existingNames.set(name, imported.id)
    }
    const identifiers = [...observed]
    let verified = 0
    for (let start = 0; start < identifiers.length; start += 20) {
      const verification = await api.post('/api/v1/admin/job-verifications', {
        headers, data: { job_ids: identifiers.slice(start, start + 20), mode: 'mark' },
      })
      if (verification.ok()) verified += (await verification.json()).data.items.filter(item => item.status === 'verified').length
      else issues.push('本批岗位核验时间保存失败')
    }
    console.log(JSON.stringify({ observed_at: stamp, candidates: candidates.length, verified, imported: count, issues }))
    if (Object.values(count).some(value => value > 0)) {
      const enrich = fileURLToPath(new URL('./enrich-job-details.mjs', import.meta.url))
      const result = await promisify(execFile)(process.execPath, [enrich], {
        env: { ...process.env, CAREERAGENT_PRIVATE_URL: local.origin },
        timeout: 600000,
        maxBuffer: 1024 * 1024,
      })
      console.log(result.stdout.trim())
    }
    if (issues.length && !candidates.length) throw new Error('本轮无有效岗位')
  } finally { await api.dispose() }
}

if (process.argv.includes('--watch')) {
  // Leave time between visits to each recruitment site.
  for (;;) {
    try { await run() }
    catch (error) { console.error(new Date().toISOString(), error.message) }
    await sleep(60 * 60 * 1000)
  }
} else {
  await run()
}
