import { request } from 'playwright'
import { existsSync } from 'node:fs'
import { readFile, writeFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'

const env = fileURLToPath(new URL('../../.env', import.meta.url))
if (existsSync(env)) process.loadEnvFile(env)
const local = new URL(process.env.CAREERAGENT_PRIVATE_URL || 'http://127.0.0.1:5181')
if (local.protocol !== 'http:' || local.hostname !== '127.0.0.1') throw new Error('此工具只连接本机 API；线上通过受控运维导入')
const dataset = new URL('../../.collection/jobs.json', import.meta.url)
const { jobs } = JSON.parse(await readFile(dataset, 'utf8'))
const api = await request.newContext({ baseURL: local.origin, timeout: 30000 })
const counts = {}
const failures = []
const observed = new Set()
try {
  const login = await api.post('/api/v1/auth/login', { data: { email: 'admin', password: process.env.DEV_ADMIN_PASSWORD } })
  if (!login.ok()) throw new Error(`本机登录 HTTP ${login.status()}`)
  const headers = { Origin: local.origin, 'X-CSRF-Token': (await login.json()).data.csrf_token }
  for (const { observed_at, ...job } of jobs) {
    if (Date.now() - Date.parse(observed_at) > 24 * 3600000) { failures.push({ company: job.company_name, reason: '超过一天的采集批次需重新采集' }); continue }
    const r = await api.post('/api/v1/job-imports', { data: job, headers })
    if (!r.ok()) { failures.push({ company: job.company_name, reason: `导入 HTTP ${r.status()}` }); continue }
    observed.add((await r.json()).data.id)
    counts[job.company_name] = (counts[job.company_name] || 0) + 1
    if (observed.size % 50 === 0) console.log(JSON.stringify({ processed: observed.size, failed: failures.length }))
  }
  let verified = 0
  const ids = [...observed]
  for (let offset = 0; offset < ids.length; offset += 20) {
    const r = await api.post('/api/v1/admin/job-verifications', { headers, data: { mode: 'mark', job_ids: ids.slice(offset, offset + 20) } })
    if (r.ok()) verified += (await r.json()).data.items.filter(i => i.status === 'verified').length
    else failures.push({ reason: `保存核验 HTTP ${r.status()}` })
  }
  const report = { imported_at: new Date().toISOString(), saved: counts, verified, failures }
  await writeFile(new URL('../../.collection/import-report.json', import.meta.url), JSON.stringify(report, null, 2))
  console.log(JSON.stringify(report))
} finally { await api.dispose() }
