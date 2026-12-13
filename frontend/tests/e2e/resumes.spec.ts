import { expect, test } from '@playwright/test'
import type { components } from '../../src/api/schema'

test('resume fields are editable before the reviewed draft updates the profile', async ({ page }) => {
  const csrf = 'resume-browser-session'
  const resumeId = '2dfb3d19-2b03-4397-a37c-109b8f46b85a'
  const envelope = <T>(data: T) => ({ data, meta: { request_id: 'resume-test' } })
  let profile: components['schemas']['ProfileDocument'] = {
    skills_in_matching: true, personalized_matching: true, collaborative_recommendations: false, allow_external_resume_processing: false,
    profile_version: 1, school: '手工填写的学校', education_level: 'bachelor',
  }
  let resume: components['schemas']['ResumeDetail'] = {
    id: resumeId, file_name: '粘贴的简历.txt', mime_type: 'text/plain', file_size_bytes: 50,
    created_at: '2026-11-27T00:00:00Z', confirmed_at: null, parse_status: 'draft',
    preview: { school: '识别出的学校', education_level: 'bachelor', graduation_year: 2027, skills: ['Python'],
      display_name: '张示例', phone: '13800000000', contact_email: 'cv@example.com',
      education_background: '示例大学 本科', professional_skills: 'Python', awards: '一等奖' },
  }
  let imported = false
  let completeConfirm: () => void = () => {}
  const pendingConfirmation = new Promise<void>(resolve => { completeConfirm = resolve })
  await page.route('**/api/v1/me', route => route.fulfill({ json: envelope({
    id: 'ed2298b9-42ef-4c28-b8c4-e3ce898ccd23', email: 'resumes@example.com', role: 'user', csrf_token: csrf,
  }) }))
  await page.route('**/api/v1/profile', route => route.fulfill({ json: envelope(profile) }))
  await page.route('**/api/v1/profile/skills', route => route.fulfill({ json: envelope({ items: [] }) }))
  await page.route('**/api/v1/resumes', route => {
    expect(route.request().headers()['x-csrf-token']).toBe(csrf)
    if (route.request().method() === 'GET') return route.fulfill({ json: envelope({ items: imported ? [resume] : [] }) })
    expect(route.request().postDataJSON().text).toContain('Python')
    imported = true
    return route.fulfill({ status: 201, json: envelope(resume) })
  })
  await page.route(`**/api/v1/resumes/${resumeId}/confirm`, async route => {
    const input: components['schemas']['ResumeConfirm'] = route.request().postDataJSON()
    expect(input.profile_version).toBe(1)
    expect(input.preview.school).toBe('已校对的学校')
    expect(input.preview.phone).toBe('13900000000')
    expect(input.preview.awards).toBe('一等奖')
    await pendingConfirmation
    profile = { ...profile, ...input.preview, profile_version: 2 }
    resume = { ...resume, preview: input.preview, parse_status: 'confirmed', confirmed_at: resume.created_at }
    return route.fulfill({ json: envelope(resume) })
  })
  await page.goto('/settings')
  const editor = page.getByRole('region', { name: '简历与技能证据' })
  await editor.getByRole('button', { name: '粘贴简历' }).click()
  await editor.getByLabel('简历文本').fill('学校：识别出的学校\n技能：Python')
  await editor.getByRole('button', { name: '解析简历' }).click()
  const profileSchool = page.getByRole('region', { name: '个人求职档案' }).getByLabel('学校', { exact: true })
  await expect(profileSchool).toHaveValue('手工填写的学校')
  await expect(editor.getByLabel('学历', { exact: true })).toHaveValue('bachelor')
  await editor.getByLabel('学校', { exact: true }).fill('已校对的学校')
  await editor.getByLabel('电话', { exact: true }).fill('13900000000')
  await editor.getByRole('button', { name: '确认写入档案' }).click()
  await expect(profileSchool).toBeDisabled()
  completeConfirm()
  await expect(profileSchool).toHaveValue('已校对的学校')
  await expect(page.getByRole('region', { name: '个人求职档案' }).getByLabel('电话', { exact: true })).toHaveValue('13900000000')
  await expect(editor.getByRole('status')).toHaveText('已确认并更新档案。')
})

test('all three job preferences support multiple selections and persist after reload', async ({ page }) => {
  const envelope = <T>(data: T) => ({ data, meta: { request_id: 'preferences-test' } })
  let profile: components['schemas']['ProfileDocument'] = {
    profile_version: 1, preferred_locations: [], target_categories: [], target_recruitment_types: [],
    skills_in_matching: true, personalized_matching: true, collaborative_recommendations: false, allow_external_resume_processing: false,
  }
  await page.route('**/api/v1/me', route => route.fulfill({ json: envelope({
    id: 'ed2298b9-42ef-4c28-b8c4-e3ce898ccd23', username: '测试用户', role: 'user', csrf_token: 'preferences-csrf',
  }) }))
  await page.route('**/api/v1/profile', route => {
    if (route.request().method() === 'PATCH') {
      const input = route.request().postDataJSON()
      expect(input.preferred_locations).toEqual(['北京', '杭州'])
      expect(input.target_categories).toEqual(['software_engineering', 'data'])
      expect(input.target_recruitment_types).toEqual(['internship', 'campus'])
      expect(input.collaborative_recommendations).toBe(true)
      profile = { ...input, profile_version: profile.profile_version + 1 }
    }
    return route.fulfill({ json: envelope(profile) })
  })
  await page.route('**/api/v1/profile/skills', route => route.fulfill({ json: envelope({ items: [] }) }))
  await page.route('**/api/v1/resumes', route => route.fulfill({ json: envelope({ items: [] }) }))
  await page.goto('/settings')
  const collaborative = page.getByRole('checkbox', { name: '允许共享岗位的收藏与投递交互参与协同推荐' })
  await expect(collaborative).not.toBeChecked()
  await collaborative.check()
  for (const label of ['北京', '杭州', '软件开发', '数据 / 算法', '实习', '校招']) {
    await page.getByRole('checkbox', { name: label, exact: true }).check()
  }
  await page.getByRole('button', { name: '保存档案', exact: true }).click()
  await expect(page.getByText('档案已保存。', { exact: true })).toBeVisible()
  await page.reload()
  await expect(collaborative).toBeChecked()
  for (const label of ['北京', '杭州', '软件开发', '数据 / 算法', '实习', '校招']) {
    await expect(page.getByRole('checkbox', { name: label, exact: true })).toBeChecked()
  }
})

test('failed parsing explains the reason and retry preserves useful partial results', async ({ page }) => {
  const envelope = <T>(data: T) => ({ data, meta: { request_id: 'parse-retry-test' } })
  const resumeId = '2dfb3d19-2b03-4397-a37c-109b8f46b85a'
  const oldRun = '851b9f78-7009-4140-9817-bb139d366862'
  const nextRun = 'd6575ae9-f6b2-44d7-bdb6-6c0d2e490624'
  let retried = false
  let parseCalls = 0
  const resume = () => ({
    id: resumeId, file_name: 'synthetic.pdf', mime_type: 'application/pdf', file_size_bytes: 300,
    created_at: '2026-12-02T00:00:00Z', confirmed_at: null, parse_status: 'draft',
    parse_run_id: retried ? nextRun : oldRun,
    discarded_fields: retried ? ['awards'] : [],
    preview: { school: '示例大学', experiences: [{ kind: 'project', organization: '课程平台' }] },
  })
  await page.route('**/api/v1/me', route => route.fulfill({ json: envelope({
    id: 'ed2298b9-42ef-4c28-b8c4-e3ce898ccd23', username: '测试用户', role: 'user', csrf_token: 'retry-csrf',
  }) }))
  await page.route('**/api/v1/profile', route => route.fulfill({ json: envelope({
    profile_version: 1, allow_external_resume_processing: true, experiences: [],
  }) }))
  await page.route('**/api/v1/profile/skills', route => route.fulfill({ json: envelope({ items: [] }) }))
  await page.route('**/api/v1/resumes', route => route.fulfill({ json: envelope({ items: [resume()] }) }))
  await page.route(`**/api/v1/resumes/${resumeId}`, route => route.fulfill({ json: envelope(resume()) }))
  await page.route(`**/api/v1/research/runs/${oldRun}`, route => route.fulfill({ json: envelope({
    run_id: oldRun, status: 'failed', error_code: 'MODEL_INVALID_OUTPUT',
  }) }))
  await page.route(`**/api/v1/research/runs/${nextRun}`, route => route.fulfill({ json: envelope({
    run_id: nextRun, status: 'succeeded', error_code: null,
  }) }))
  await page.route(`**/api/v1/resumes/${resumeId}/parse`, route => {
    expect(route.request().postDataJSON().allow_external_model).toBe(true)
    retried = true
    parseCalls++
    return route.fulfill({ status: 202, json: envelope({ run_id: nextRun, status: 'queued' }) })
  })
  await page.goto('/settings')
  const editor = page.getByRole('region', { name: '简历与技能证据' })
  await editor.getByRole('button', { name: '查看', exact: true }).click()
  await expect(editor.getByRole('status')).toContainText('字段格式不符合要求')
  await expect(editor.getByLabel('学校', { exact: true })).toHaveValue('示例大学')
  await editor.getByRole('button', { name: '使用 AI 重新提取', exact: true }).click()
  await expect(editor.getByRole('status').filter({ hasText: '获奖荣誉' })).toContainText('保留本地结果')
  await expect(editor.getByRole('button', { name: '确认写入档案', exact: true })).toBeEnabled()
  await expect(editor.getByLabel('机构或项目', { exact: true })).toHaveValue('课程平台')
  // The server deduplicates a re-upload and returns its old terminal run ID.
  // This must still start an explicitly requested new AI parse.
  await page.route('**/api/v1/resumes/pdf', route => route.fulfill({ status: 201, json: envelope(resume()) }))
  await editor.getByRole('checkbox', { name: /本次使用 DeepSeek/ }).check()
  await editor.locator('input[type=file]').setInputFiles({ name: 'synthetic.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-synthetic') })
  await editor.getByRole('button', { name: '解析简历', exact: true }).click()
  await expect.poll(() => parseCalls).toBe(2)
})
