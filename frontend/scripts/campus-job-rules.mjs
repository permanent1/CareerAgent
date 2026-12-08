import { jobCandidate } from './china-job-rules.mjs'

export function campusContext(provider, item, selection = '') {
  let category, evidence
  if (provider === 'byte') {
    const subject = item.job_subject?.name?.zh_cn || item.job_subject?.name?.i18n || ''
    const type = item.recruit_type
    if (type?.parent?.name !== '校招') return null
    if (type.name === '正式' && /校招|校园招聘/.test(subject)) category = 'campus'
    if (type.name === '实习' && subject === '日常实习') category = 'daily_internship'
    if (type.name === '实习' && subject === 'ByteIntern' && /ByteIntern[：:][^\n]*提供转正机会/.test(item.description)) category = 'conversion_internship'
    evidence = JSON.stringify({ recruit_type: type, job_subject: item.job_subject,
      programme_statement: item.description.match(/(?:ByteIntern|日常实习)[：:][^\n]*/)?.[0] })
  } else if (provider === 'huawei') {
    if (item.scenarioName === '应届生') category = 'campus'
    evidence = JSON.stringify({ jobType: 'CR', scenarioName: item.scenarioName, scenarioCode: item.scenarioCode, advertisementId: item.advertisementId })
  } else if (provider === 'meituan') {
    if (selection === '1' && item.jobType === '1') category = 'campus'
    if (selection === '2' && item.jobType === '2') category = 'conversion_internship'
    if (selection === '6' && item.jobType === '2') category = 'daily_internship'
    evidence = JSON.stringify({ request_hiringType: `4_${selection}`, jobUnionId: item.jobUnionId, jobType: item.jobType,
      official_enum: { parent: '校园招聘', code: selection, name: { 1: '应届生', 2: '转正实习', 6: '日常实习' }[selection] } })
  } else if (provider === 'jd') {
    if (selection === 'present' && item.planId) category = 'campus'
    // Unspecified internships stay unknown; a possible conversion is not a category.
    evidence = JSON.stringify({ query_type: selection, project_type: '应届生', planId: item.planId, publishId: item.publishId })
  } else if (provider === 'xhs') {
    if (/校招/.test(item.positionName) && selection === 'campus_autumn_27') category = 'campus'
    evidence = JSON.stringify({ recruitType: 'campus', jobProjects: [selection], positionName: item.positionName })
  } else if (provider === 'tencent') {
    if (['1', '14'].includes(String(item.projectId))) category = 'campus'
    if (['4', '12'].includes(String(item.projectId))) category = 'daily_internship'
    evidence = JSON.stringify({ projectId: item.projectId, projectName: item.projectName, recruitLabelName: item.recruitLabelName })
  } else if (provider === 'xiaomi') {
    const subject = item.job_subject?.name?.zh_cn || ''
    if (item.recruit_type?.parent?.name === '校招' && item.recruit_type.name === '正式' && subject === '2027届校园招聘计划') category = 'campus'
    evidence = JSON.stringify({ recruit_type: item.recruit_type, job_subject: item.job_subject })
  } else if (provider === 'netease') {
    if (String(item.projectId) === '103' && selection === '网易互联网2027届校园招聘') category = 'campus'
    evidence = JSON.stringify({ projectId: item.projectId, projectName: selection, positionId: item.id })
  } else if (provider === 'alibaba') {
    if (item.status !== 'recruit') return null
    if (String(item.batchId) === '100000760001' && item.categoryType === 'freshman' && item.batchName === '阿里巴巴2027届应届生') category = 'campus'
    if (String(item.batchId) === '100000560002' && item.categoryType === 'project' && item.batchName === '阿里巴巴日常实习生') category = 'daily_internship'
    evidence = JSON.stringify({ batchId: item.batchId, batchName: item.batchName, categoryType: item.categoryType, status: item.status })
  }
  return category ? { category, evidence, mapping_version: 'campus-v1' } : null
}

export function campusCandidate(provider, item, selection = '') {
  const context = campusContext(provider, item, selection)
  if (!context) return null
  let row
  if (provider === 'byte') row = jobCandidate('字节跳动', item.title,
    (item.city_list?.length ? item.city_list : [item.city_info]).filter(Boolean).map(x => x.name).join('、'),
    `https://jobs.bytedance.com/campus/position/${item.id}/detail`, item.description, item.requirement, item.job_category?.name)
  if (provider === 'huawei') row = jobCandidate('华为', item.jobName, item.workPlace,
    `https://career.huawei.com/cn/job-details?advertisementId=${item.advertisementId}`, item.mainBusiness, item.jobRequire, item.categoryName)
  if (provider === 'meituan') row = jobCandidate('美团', item.name, (item.cityList || []).map(x => x.name).join('、'),
    `https://zhaopin.meituan.com/web/position/detail?jobUnionId=${item.jobUnionId}`, item.jobDuty, item.jobRequirement, item.jobFamily)
  if (provider === 'jd') row = jobCandidate('京东', item.positionName,
    (item.requirementVoList || []).map(x => x.workCity).join('、'),
    `https://campus.jd.com/#/details?id=${item.publishId}`, item.workContent, item.qualification, item.jobDirection)
  if (provider === 'xhs') row = jobCandidate('小红书', item.positionName, item.workplace,
    `https://job.xiaohongshu.com/campus/position/${item.positionId}`, item.duty, item.qualification, item.directionName)
  if (provider === 'tencent') row = jobCandidate('腾讯', item.positionTitle, item.workCities,
    `https://join.qq.com/post_detail.html?postid=${item.postId}`, item.workResponsibilities, item.workRequirements, item.positionFamily === 2 ? '研发' : '')
  if (provider === 'xiaomi') {
    const functionName=item.job_function?.name || ''
    if (!['软件研发类','算法类','运维类'].includes(functionName) && !(functionName==='测试类' && /软件测试|测试开发|自动化测试/.test(item.title))) return null
    row = jobCandidate('小米', item.title,
      (item.city_list?.length ? item.city_list : [item.city_info]).filter(Boolean).map(x => x.name).join('、'),
      `https://xiaomi.jobs.f.mioffice.cn/campus/position/${item.id}/detail`, item.description, item.requirement, functionName)
  }
  if (provider === 'netease') row = jobCandidate('网易', item.positionName, item.workPlaceName,
    `https://campus.163.com/app/detail/index?id=${item.id}&projectId=${item.projectId}`, item.positionDescription, item.positionRequirement, item.positionTypeName)
  if (provider === 'alibaba') row = jobCandidate('阿里巴巴', item.name, (item.workLocations || []).join('、'),
    `https://campus-talent.alibaba.com/campus/position/${item.id}`, item.description, item.requirement, item.categoryName)
  return row ? { ...row, recruitment_context: context } : null
}
