import { expect, test } from '@playwright/test'
import type { ResearchReport } from '../../src/api/research'

for (const mode of ['profile', 'comparison', 'legacy'] as const) {
  test(`decision report shows actionable evidence and retains history: ${mode}`, async ({ page }) => {
    const runId = 'e234e624-c61b-41bc-812c-9af720cb5021'
    const job = 'c49ace24-0efe-4f4f-9c95-5d01360fb707'
    const snapshot = '88a59f27-e805-4922-b9b6-e565fe80460a'
    const cite = 'af243eea-9cdc-40ca-b7dd-85ee5576b4fa'
    const time = '2026-12-05T02:00:00Z'
    const path = `/api/v1/research/runs/${runId}`
    const profile = mode === 'profile'
    const envelope = <T>(data: T) => ({ data, meta: { request_id: 'decision-browser-test' } })
    const report: ResearchReport = {
      id: 'bb393500-5838-4bf4-bbc9-851ca58455c9', run_id: runId, question: '应该先投什么，如何准备？',
      title: '求职决策报告', summary: '对照本次岗位要求，先整理真实工程证据。', generated_at: time,
      graph_version: 'career-research-v2', prompt_version: 'career-report-v2', model_id: null,
      requested_companies: [], keyword: null, city: null, scope: 'all', sample_limit: 20,
      sources: [{ job_id: job, snapshot_id: snapshot, company: '样例公司', title: '后端开发校招', location: '上海',
        source_url: 'https://example.org/campus', snapshot_version: 1, captured_at: time, last_verified_at: time, verification_status: 'open_confirmed' }],
      evidence: [{ id: cite, job_id: job, snapshot_id: snapshot, field: 'requirements', excerpt: '熟悉Python服务开发与Redis缓存设计。' }],
      findings: [{ key: 'source', kind: 'source_fact', text: 'JD 原文：熟悉Python服务开发与Redis缓存设计。', evidence_ids: [cite] }],
      skills: [{ skill: 'Redis', job_count: 1, company_count: 1, evidence_ids: [cite] }], matches: [], limitations: ['结论仅覆盖本次样本。'],
      decision: mode === 'legacy' ? null : {
        version: 'decision-v2', focus: 'career_report', profile_used: profile, summary: profile ? '先补充Redis的工程证据，再准备投递。' : '未使用有效个人档案，仅提供岗位对比。',
        synthesis_mode: 'local', narrative: null,
        jobs: [{ job_id: job, snapshot_id: snapshot, priority: 1, recommendation: profile ? 'prepare_first' : 'compare_only',
          rationale: profile ? '已有Python项目证据，Redis实践尚未在档案体现。' : '本次未使用个人档案，不能判断个人适配。',
          recruitment_category: 'campus', degree: 'bachelor', graduation_year: 2027, salary: null, deadline_at: null,
          mentioned_skills: ['Python', 'Redis'], supported_skills: profile ? ['Python'] : [], missing_evidence: profile ? ['Redis'] : [],
          requirement_notes: ['任选一门语言，已有 Python 证据时无需将同组全部补齐。'],
          blockers: [], questions: ['薪资未披露，请向招聘方确认。'], evidence_ids: [cite] }],
        skill_priorities: [{ skill: 'Redis', job_count: 1, missing_evidence_count: profile ? 1 : null, job_ids: [job], evidence_ids: [cite] }],
        actions: [{ priority: 'P1', category: 'practice', title: '验证缓存与幂等方案', when: '第2至第5天', task: '实现Redis缓存过期与幂等控制。',
          deliverable: '代码、并发测试记录与失败恢复说明', done_when: '可以现场运行并复现失败路径', job_ids: [job], evidence_ids: [cite] }],
      },
    }
    const run = { run_id: runId, kind: 'research', status: 'succeeded', status_url: path, events_url: path + '/events',
      created_at: time, deadline_at: time, started_at: time, finished_at: time, cancel_requested_at: null, last_event_id: 0, error_code: null, report_id: report.id }
    await page.route('**/api/v1/me', route => route.fulfill({ json: envelope({ id: runId, email: 'decision@example.org', role: 'user', csrf_token: 'decision-session' }) }))
    await page.route('**/api/v1/jobs?*', route => route.fulfill({ json: envelope({ items: [], total: 0, company_facets: [] }) }))
    await page.route('**/api/v1/research/options', route => route.fulfill({ json: envelope({ runtime_check_enabled: false, model_planning_enabled: true }) }))
    await page.route('**/api/v1/research/runs', route => route.fulfill({ json: envelope({ items: [run] }) }))
    await page.route(`**${path}/sources`, route => route.fulfill({ json: envelope({ items: report.sources }) }))
    await page.route(`**${path}/report`, route => route.fulfill({ json: envelope(report) }))
    await page.goto(`/research?run=${runId}`)
    await expect(page.getByRole('heading', { name: '求职决策报告' })).toBeVisible()
    if (mode === 'legacy') {
      await expect(page.getByRole('heading', { name: '岗位条件与职责' })).toBeVisible()
      await expect(page.getByRole('heading', { name: '先看结论' })).toHaveCount(0)
    } else {
      await expect(page.getByRole('heading', { name: '先看结论' })).toBeVisible()
      await expect(page.getByRole('heading', { name: '接下来怎么做' })).toBeVisible()
      await expect(page.getByText('代码、并发测试记录与失败恢复说明')).toBeVisible()
      await expect(page.getByText('薪资未披露 / 截止时间未披露')).toBeVisible()
      await expect(page.getByText('任选一门语言，已有 Python 证据时无需将同组全部补齐。')).toBeVisible()
      const link = page.locator('.decision-job').getByRole('link', { name: '后端开发校招' })
      await expect(link).toHaveAttribute('href', `/jobs?job=${job}&snapshot=${snapshot}`)
      await page.getByText('查看岗位原文证据', { exact: true }).click()
      await expect(page.locator('.condition-details blockquote')).toHaveText('熟悉Python服务开发与Redis缓存设计。')
      if (profile) await expect(page.getByText('档案待补充证据', { exact: true })).toBeVisible()
      else await expect(page.getByText('档案待补充证据', { exact: true })).toHaveCount(0)
      await page.setViewportSize({ width: 390, height: 844 })
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
      if (profile) await page.screenshot({ path: '../.collection/research-decision-mobile.png', fullPage: true })
      await page.setViewportSize({ width: 1440, height: 1000 })
      if (profile) await page.screenshot({ path: '../.collection/research-decision-desktop.png', fullPage: true })
    }
  })
}
