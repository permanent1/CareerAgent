import { describe, expect, it } from 'vitest'
// @ts-expect-error The operational collector runs as a Node ES module.
import { chinaLocations, feishuDetailUrl, jobCandidate } from '../scripts/china-job-rules.mjs'
// @ts-expect-error The operational collector runs as a Node ES module.
import { adaptLargeEmployer, collectLargeEmployer } from '../scripts/large-employers.mjs'

describe('official Chinese technical job selection', () => {
  it('resolves official detail paths from list and portal entry URLs', () => {
    expect(feishuDetailUrl('https://xiaopeng.jobs.feishu.cn/index/position/list', '123')).toBe('https://xiaopeng.jobs.feishu.cn/index/position/123/detail')
    expect(feishuDetailUrl('https://example.jobs.feishu.cn/index/', '123')).toBe('https://example.jobs.feishu.cn/index/position/123/detail')
  })
  it('does not infer a Chinese workplace from a foreign listing', () => {
    expect(chinaLocations('Singapore')).toBe('')
    expect(chinaLocations('北京、新加坡')).toBe('')
    expect(chinaLocations('Shenzhen')).toBe('深圳')
    expect(chinaLocations('广东·深圳市 上海市 北京市')).toBe('北京、上海、深圳')
  })
  it('rejects summaries, nontechnical positions and unsafe source URLs', () => {
    const body = '负责 Python 服务研发和系统设计，保障服务稳定运行。'.repeat(10)
    expect(jobCandidate('公司', '研发工程师', '北京', 'https://example.com/job/1', body)).toMatchObject({ company_name: '公司', location_text: '北京' })
    expect(jobCandidate('公司', '研发工程师', '美国', 'https://example.com/job/1', body)).toBeNull()
    expect(jobCandidate('公司', '销售经理', '北京', 'https://example.com/job/1', body)).toBeNull()
    expect(jobCandidate('公司', '研发工程师', '北京', 'https://example.com/job/1', '简介')).toBeNull()
    expect(jobCandidate('公司', '研发工程师', '北京', 'http://example.com/job/1', body)).toBeNull()
  })
})

describe('large employer public lists', () => {
  const body = '负责服务端系统设计、研发和性能优化，熟悉 Python 和数据库。'.repeat(8)
  it('keeps the source-specific public detail IDs and requirements', () => {
    expect(adaptLargeEmployer('华为', { advertisementId: 123, jobName: '后端开发工程师', workPlace: '深圳',
      mainBusiness: body, jobRequire: '熟悉数据库事务', jobFamilyName: '研发族' })).toMatchObject({
      source_url: 'https://career.huawei.com/cn/job-details?advertisementId=123', location_text: '深圳',
      text: expect.stringContaining('熟悉数据库事务'),
    })
    expect(adaptLargeEmployer('京东', { requirementId: 456, positionNameOpen: '软件开发工程师',
      workCity: '北京市', workContent: body, qualification: '熟悉 Python' })).toMatchObject({
      source_url: 'https://zhaopin.jd.com/web/job-info-detail?requementId=456', location_text: '北京',
    })
    expect(adaptLargeEmployer('字节跳动', { id: '789', title: '后端开发工程师', city_list: [],
      city_info: { name: '上海' }, description: body })).toMatchObject({ location_text: '上海' })
    expect(adaptLargeEmployer('京东', { requirementId: 457, positionNameOpen: '销售经理',
      workCity: '北京', workContent: body })).toBeNull()
  })
  it('does not skip the rest of page one when requesting larger pages', async () => {
    const requested: number[] = []
    const item = (id: number) => ({ jobUnionId: String(id), name: '后端开发工程师', cityList: [{ name: '北京' }], jobDuty: body })
    const seed = { url: () => 'https://zhaopin.meituan.com/api/official/job/getJobList', request: () => ({
      allHeaders: async () => ({ ':authority': 'zhaopin.meituan.com', 'content-length': '99' }),
      postDataJSON: () => ({ page: { pageNo: 1, pageSize: 10 } }),
    }) }
    const page = { goto: async () => {}, waitForResponse: async () => seed,
      request: { post: async (_url: string, options: { data: { page: { pageNo: number } }; headers: Record<string, string> }) => {
        expect(options.headers).not.toHaveProperty(':authority')
        requested.push(options.data.page.pageNo)
        return { ok: () => true, json: async () => ({ status: 1, data: { list: [item(11), item(12)] } }) }
      } },
    }
    const rows = await collectLargeEmployer(page, '美团', 2)
    expect(requested).toEqual([1])
    expect(rows.map((row: { source_url: string }) => row.source_url)).toEqual([
      'https://zhaopin.meituan.com/web/position/detail?jobUnionId=11',
      'https://zhaopin.meituan.com/web/position/detail?jobUnionId=12',
    ])
  })
})
