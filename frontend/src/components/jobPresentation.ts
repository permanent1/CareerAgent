import type { JobSummary } from '../api/jobs'

export const statusLabels = {
  open_confirmed: '已核验开放',
  closed_confirmed: '已确认关闭',
  stale: '待核验',
  unverified: '未核验',
  suspected_removed: '疑似下架',
} satisfies Record<JobSummary['verification_status'], string>

export const sourceLabels = {
  source_page: '岗位来源页',
  careers_home: '招聘官网首页',
  user_link: '收录来源页',
  user_text: '收录文本',
} satisfies Record<JobSummary['source_kind'], string>

const dates = new Intl.DateTimeFormat('zh-CN', { year: 'numeric', month: '2-digit', day: '2-digit' })
const times = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short', hour12: false })

export function formatJobDate(value: string | null | undefined, withTime = false) {
  if (!value) return '未记录'
  const date = new Date(value)
  return Number.isNaN(date.valueOf()) ? '未记录' : (withTime ? times : dates).format(date)
}

export const employmentLabels: Record<string, string> = {
  full_time: '全职', part_time: '兼职',
  internship: '实习', contract: '合同制', freelance: '自由职业',
  temporary: '临时', campus: '应届生正式岗', experienced: '社招',
  daily_internship: '日常实习', conversion_internship: '转正实习',
}

export const recruitmentCategories = { campus: '应届生正式岗', daily_internship: '日常实习', conversion_internship: '转正实习' } as const

export const degreeLabels: Record<string, string> = {
  associate: '大专', bachelor: '本科', master: '硕士', doctorate: '博士',
}

export const categoryLabels: Record<string, string> = {
  software_engineering: '软件开发', devops: 'DevOps / 基础设施', data: '数据 / 算法', testing: '测试',
}

export function qualifications(job: JobSummary) {
  const { employment_type, degree_requirement, graduation_year, min_experience_months } = job
  return [employment_type && (employmentLabels[employment_type] ?? employment_type),
    degree_requirement && (degreeLabels[degree_requirement] ?? degree_requirement),
    graduation_year && `${graduation_year} 届`,
    min_experience_months !== null && `至少 ${min_experience_months} 个月经验`].filter(Boolean).join(' · ')
}

const collectedSummary = /^(?:官网岗位列表采集|官网资料摘要)/

export function isCollectedSummary(text: string) {
  return collectedSummary.test(text.trimStart())
}

export function jobPreview(text: string | null) {
  if (!text || !isCollectedSummary(text)) return text
  return text.split(/\r?\n/)
    .map(line => line.trim())
    .filter(line => line && !isCollectedSummary(line) && !/^(采集时间|招聘类型)[^：:]*[：:]/.test(line))
    .map(line => line.replace(/^(职位方向[：:])\s*职位方向[：:]\s*/, '$1'))
    .join(' · ')
}

export function httpLink(value: string | null | undefined) {
  if (!value) return undefined
  try {
    const url = new URL(value)
    if (['https:', 'http:'].includes(url.protocol) && !url.username && !url.password) return url.href
  } catch {
    return undefined
  }
}
