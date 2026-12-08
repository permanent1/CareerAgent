import { expect, test } from '@playwright/test'
import type { components } from '../../src/api/schema'

type Schemas = components['schemas']

test('learning targets, narrow-screen graph, notes and plan use the same knowledge point', async ({ page }) => {
  const id = '399dcef0-c624-4d0e-8f61-d3454439589d'
  const timestamp = '2026-11-28T12:00:00Z'
  const skill: Schemas['SkillInfo'] = { id, code: 'python', category: '编程语言', version: 1, name: 'Python', aliases: ['Python3'] }
  let progress: Schemas['Progress'] = { skill_id: id, learning_status: 'not_started', notes: '', allow_matching: false, passed_practice: false, version: 0 }
  const guide = { summary: '逐行迭代无需构造整份列表。', analogy: '按需从传送带取件。', goals: ['验证内存与输出'], example: '用本地文件比较两种实现。', interview: '为什么要处理空文件？', minutes: 60 }
  const envelope = <T>(data: T) => ({ data, meta: { request_id: 'learning-browser' } })
  await page.route('**/api/v1/me', route => route.fulfill({ json: envelope({ id, email: 'study@example.com', role: 'user', csrf_token: 'study-token' }) }))
  await page.route('**/api/v1/jobs?*', route => route.fulfill({ json: envelope({ items: [], total: 0, page: 1, page_size: 50, semantic_status: 'not_requested', personalized: false }) }))
  await page.route('**/api/v1/learning/catalog', route => route.fulfill({ json: envelope({ items: [skill] }) }))
  await page.route('**/api/v1/learning/graph', route => route.fulfill({ json: envelope({ nodes: [{ ...skill, origin: 'recommended', prerequisites: [], evidence: [] }], sources: [], qualifications: [], dictionary_version: 'browser-curriculum' }) }))
  await page.route(`**/api/v1/learning/skills/${id}`, route => route.fulfill({ json: envelope({ ...skill, guide, progress, prerequisites: [], related_jobs: [], questions: [], recent_attempts: [], external_tutor: false, resources: [{ id, title: 'Python 官方教程', url: 'https://docs.python.org/3/tutorial/', provider: 'Python', resource_type: 'documentation', language: 'en', review_status: 'approved', last_checked_at: timestamp }] }) }))
  await page.route(`**/api/v1/learning/skills/${id}/progress`, route => {
    expect(route.request().headers()['x-csrf-token']).toBe('study-token')
    const update = route.request().postDataJSON() as Schemas['ProgressChange']
    expect(update).toMatchObject({ expected_version: 0, notes: '保留验证记录', learning_status: 'completed', allow_matching: false })
    progress = { ...progress, ...update, version: 1 }
    return route.fulfill({ json: envelope(progress) })
  })
  await page.route('**/api/v1/learning/plans', route => {
    if (route.request().method() === 'GET') return route.fulfill({ json: envelope({ items: [] }) })
    expect(route.request().postDataJSON().direction).toBe('backend')
    return route.fulfill({ status: 201, json: envelope({ id, status: 'draft', version: 1, title: '岗位学习计划', weekly_minutes: 300, target_date: '2026-12-26', created_at: timestamp, remaining_minutes: 0, weeks_available: 4, over_budget: false, targets: [], items: [{ skill, progress, estimated_minutes: 60, week: 1, prerequisites: [], goals: guide.goals }] }) })
  })

  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/learn')
  const list = page.getByRole('list', { name: '有序技能列表' })
  await expect(list).toBeVisible()
  await list.getByRole('button', { name: 'Python' }).click()
  const detail = page.getByRole('region', { name: '知识详情' })
  await expect(detail.getByRole('link', { name: 'Python 官方教程' })).toHaveAttribute('href', 'https://docs.python.org/3/tutorial/')
  await detail.getByRole('button', { name: '学习记录' }).click()
  await detail.getByLabel('学习笔记').fill('保留验证记录')
  await detail.getByLabel('学习进度').selectOption('completed')
  await detail.getByRole('button', { name: '保存学习记录' }).click()
  await expect(detail.getByText('学习记录已保存。')).toBeVisible()
  await page.getByRole('button', { name: '生成学习计划' }).click()
  await expect(page.getByRole('list', { name: '计划任务' })).toContainText('已完成')
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
})
