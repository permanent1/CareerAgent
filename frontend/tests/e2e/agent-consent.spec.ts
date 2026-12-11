import { expect, test } from '@playwright/test'

test('autonomous reasoning and online access require separate consent per research', async ({ page }) => {
  const submitted: Record<string, unknown>[] = []
  const envelope = (data: unknown) => ({ data, meta: { request_id: 'agent-consent-test' } })
  await page.route('**/api/v1/me', route => route.fulfill({ json: envelope({
    id: '2141476d-a6cc-4b8a-99fe-af26440d9455', email: 'consent@example.test',
    role: 'user', csrf_token: 'test-csrf',
  }) }))
  await page.route('**/api/v1/jobs?*', route => route.fulfill({ json: envelope({
    items: [], total: 0, page: 1, page_size: 20, semantic_status: 'not_requested',
  }) }))
  await page.route('**/api/v1/research/options', route => route.fulfill({ json: envelope({
    runtime_check_enabled: false, model_planning_enabled: true,
    autonomous_agents_enabled: true, web_tools_enabled: true,
  }) }))
  await page.route('**/api/v1/research/runs', route => {
    if (route.request().method() === 'POST') {
      submitted.push(route.request().postDataJSON())
      return route.fulfill({ status: 422, json: { error: {
        code: 'TEST_INPUT', message: '请调整研究范围', request_id: 'test',
      } } })
    }
    return route.fulfill({ json: envelope({ items: [] }) })
  })
  await page.goto('/research')
  await page.getByLabel('研究问题').fill('比较后端开发岗位的技术要求')
  const autonomous = page.getByLabel('允许专业 Agent 自主协作')
  const web = page.getByLabel('允许在线检索公开资料')
  await expect(autonomous).not.toBeChecked()
  await expect(autonomous).toBeDisabled()
  await expect(web).not.toBeChecked()
  await page.getByRole('button', { name: '发起研究', exact: true }).click()
  await expect.poll(() => submitted.length).toBe(1)
  expect(submitted[0]).toMatchObject({ allow_agent_reasoning: false, allow_web_access: false })
  await page.getByLabel('允许 AI 分析本次问题与岗位原文证据').check()
  await autonomous.check()
  await web.check()
  await page.getByRole('button', { name: '发起研究', exact: true }).click()
  await expect.poll(() => submitted.length).toBe(2)
  expect(submitted[1]).toMatchObject({
    allow_external_model: true, allow_agent_reasoning: true, allow_web_access: true,
  })
  await page.getByLabel('允许 AI 分析本次问题与岗位原文证据').uncheck()
  await expect(autonomous).not.toBeChecked()
  await expect(autonomous).toBeDisabled()
})

test('completed report shows grounded collaboration and online references on mobile', async ({ page }) => {
  const id = '2141476d-a6cc-4b8a-99fe-af26440d9455'
  const base = `/api/v1/research/runs/${id}`
  const envelope = (data: unknown) => ({ data, meta: { request_id: 'report-collaboration' } })
  const run = { run_id: id, kind: 'research', status: 'succeeded', status_url: base,
    events_url: base + '/events', last_event_id: 0, question: '比较公开岗位资料',
    created_at: '2026-12-11T08:00:00Z' }
  await page.route('**/api/v1/me', route => route.fulfill({ json: envelope({
    id, username: '报告测试', role: 'user', csrf_token: 'test',
  }) }))
  await page.route('**/api/v1/jobs?*', route => route.fulfill({ json: envelope({ items: [], total: 0 }) }))
  await page.route('**/api/v1/research/options', route => route.fulfill({ json: envelope({ runtime_check_enabled: false }) }))
  await page.route('**/api/v1/research/runs', route => route.fulfill({ json: envelope({ items: [run] }) }))
  await page.route(`**${base}`, route => route.fulfill({ json: envelope(run) }))
  await page.route(`**${base}/sources`, route => route.fulfill({ json: envelope({ items: [] }) }))
  await page.route(`**${base}/events?*`, route => route.fulfill({
    contentType: 'text/event-stream', body: '',
  }))
  await page.route(`**${base}/report`, route => route.fulfill({ json: envelope({
    id, run_id: id, title: '协作研究报告', question: '比较公开岗位资料', summary: '已核对资料。',
    sources: [], evidence: [], findings: [], skills: [], matches: [], limitations: [],
    scope: 'public', sample_limit: 20, requested_companies: [],
    generated_at: '2026-12-11T08:00:00Z', graph_version: 'career-research-v3',
    agent_collaboration: { mode: 'autonomous', rounds: 3, limitations: [], messages: [
      { sender: 'observer', recipient: 'supervisor', summary: '已核对公开资料。', evidence_ids: ['a'.repeat(64)] },
    ] },
    web_sources: [{ id: 'a'.repeat(64), url: 'https://example.com/reference', title: '公开技术资料',
      excerpt: '<script>window.compromised=true</script>' + '正文'.repeat(100),
      fetched_at: '2026-12-11T07:59:00Z', content_hash: 'b'.repeat(64) }],
  }) }))
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`/research?run=${id}`)
  const collaboration = page.getByRole('region', { name: 'Agent 协作记录' })
  await expect(collaboration).toContainText('自主 Agent 协作')
  await collaboration.getByText('查看 Agent 交流', { exact: false }).click()
  await expect(collaboration).toContainText('已核对公开资料。')
  const sources = page.getByRole('region', { name: '在线参考资料' })
  await sources.getByText('公开技术资料', { exact: true }).click()
  await expect(sources.getByRole('link', { name: '查看来源' })).toHaveAttribute('href', 'https://example.com/reference')
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  expect(await page.evaluate(() => 'compromised' in window)).toBe(false)
})
