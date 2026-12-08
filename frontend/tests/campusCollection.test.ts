import { expect, it } from 'vitest'
// @ts-expect-error Operational collectors are Node ES modules.
import { campusContext, campusCandidate } from '../scripts/campus-job-rules.mjs'

it('uses official campus project metadata rather than job title guesses', () => {
  const item = { recruit_type: { name: '实习', parent: { name: '校招' } }, job_subject: { name: { zh_cn: 'ByteIntern' } },
    description: 'ByteIntern：面向2027届毕业生，为符合岗位要求的同学提供转正机会。' }
  expect(campusContext('byte', item)?.category).toBe('conversion_internship')
  expect(campusContext('byte', { ...item, description: '表现好有机会转正' })).toBeNull()
  expect(campusContext('byte', { ...item, recruit_type: { name: '实习', parent: { name: '社招' } } })).toBeNull()
  expect(campusContext('byte', { ...item, job_subject: null })).toBeNull()
})

it('keeps daily, conversion and graduate sources distinct and rejects unknown internships', () => {
  expect(campusContext('meituan', { jobType: '2' }, '6')?.category).toBe('daily_internship')
  expect(campusContext('meituan', { jobType: '2' }, '2')?.category).toBe('conversion_internship')
  expect(campusContext('meituan', { jobType: '1' }, '1')?.category).toBe('campus')
  expect(campusContext('meituan', { jobType: '3' }, '1')).toBeNull()
  expect(campusContext('huawei', { scenarioName: '实习生' })).toBeNull()
  expect(campusContext('huawei', { scenarioName: '应届生' })?.category).toBe('campus')
  expect(campusContext('tencent', { projectId: 4 })?.category).toBe('daily_internship')
  expect(campusContext('tencent', { projectId: 2 })).toBeNull()
})

it('keeps real campus links, domestic locations and excludes nontechnical or summary-only records', () => {
  const item = { positionName: '后端开发工程师', planId: 56, publishId: 123, requirementVoList: [{ workCity: '北京市-北京市' }],
    workContent: '负责后端研发、数据库与性能优化。'.repeat(12), qualification: '本科应届毕业生' }
  const row = campusCandidate('jd', item, 'present')
  expect(row).toMatchObject({ source_url: 'https://campus.jd.com/#/details?id=123', recruitment_context: { category: 'campus' } })
  expect(campusCandidate('jd', { ...item, positionName: '销售经理' }, 'present')).toBeNull()
  expect(campusCandidate('jd', { ...item, workContent: '', qualification: '' }, 'present')).toBeNull()
})

it('requires exact new employer project metadata and rejects generic internships or closed positions', () => {
  const graduate = { status: 'recruit', batchId: 100000760001, batchName: '阿里巴巴2027届应届生', categoryType: 'freshman' }
  expect(campusContext('alibaba', graduate)?.category).toBe('campus')
  expect(campusContext('alibaba', { ...graduate, status: 'closed' })).toBeNull()
  expect(campusContext('alibaba', { ...graduate, batchId: 99 })).toBeNull()
  expect(campusContext('alibaba', { status: 'recruit', batchId: 100000560002, batchName: '阿里巴巴日常实习生', categoryType: 'project' })?.category).toBe('daily_internship')
  expect(campusContext('netease', { projectId: 103 }, '网易互联网2027届校园招聘')?.category).toBe('campus')
  expect(campusContext('netease', { projectId: 104 }, '网易互联网2027届校园招聘')).toBeNull()
  expect(campusContext('xiaomi', { recruit_type: { name: '实习', parent: { name: '校招' } }, job_subject: { name: { zh_cn: '实习生招聘计划' } } })).toBeNull()
  const xiaomi = { id: '123', title: '后端开发工程师', city_list: [{ name: '北京' }], job_function: { name: '软件研发类' }, recruit_type: { name: '正式', parent: { name: '校招' } },
    job_subject: { name: { zh_cn: '2027届校园招聘计划' } }, description: '负责后端开发和数据库性能优化。'.repeat(12), requirement: '本科及以上学历' }
  expect(campusCandidate('xiaomi', xiaomi)?.source_url).toBe('https://xiaomi.jobs.f.mioffice.cn/campus/position/123/detail')
  expect(campusCandidate('xiaomi', { ...xiaomi, city_list: [{ name: '新加坡' }] })).toBeNull()
  expect(campusCandidate('xiaomi', { ...xiaomi, title: '电池系统结构设计工程师', job_function: { name: '硬件研发类' } })).toBeNull()
})
