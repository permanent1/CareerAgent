import { jobCandidate, feishuDetailUrl, chinaLocations } from './china-job-rules.mjs'

const context = (category, evidence) => ({ category, evidence: JSON.stringify(evidence), mapping_version: 'campus-v2' })
const computing = /软件|算法|数据|计算|网络|安全|嵌入|开发|前端|后端|客户端|服务端|运维|测试开发|自动化测试|软件测试|图像|视觉|渲染|编译|引擎|芯片|控制|数字化|数字管理|\bAI\b|LLM|GPU|ASIC|FPGA|SRE|Infra|SDK|Onboard/i
const physical = /精益|工艺|电池|座椅|车身|内饰|外饰|底盘|制动|悬架|整车|转向|传动|电驱|热管理|线束|电子电气|电机|材料|机械|结构|包装|电源|充电|气动|射频|光学/
export function additionalCampusCandidate(provider, item, meta = {}) {
  let row, proof
  if (provider === 'feishu') {
    const type=item.recruit_type, subject=item.job_subject?.name?.zh_cn || item.job_subject?.name?.i18n || meta.subject?.name || ''
    if (!['校招','Campus'].includes(type?.parent?.name)) return null
    if (['正式','Regular'].includes(type.name) && !/实习|intern/i.test(item.title)) proof=context('campus',{recruit_type:type,job_subject:item.job_subject})
    if (['实习','Intern','Internship'].includes(type.name) && /日常实习/.test(subject)) proof=context('daily_internship',{recruit_type:type,job_subject:item.job_subject,source_filter:meta.subject})
    if (['实习','Intern','Internship'].includes(type.name) && /转正实习|留用实习/.test(subject)) proof=context('conversion_internship',{recruit_type:type,job_subject:item.job_subject})
    row=jobCandidate(meta.company,item.title,(item.city_list?.length?item.city_list:[item.city_info]).filter(Boolean).map(c=>c.name).join('、'),feishuDetailUrl(meta.home,item.id),item.description,item.requirement,item.job_function?.name||item.job_category?.name)
  } else if(provider==='kwai') {
    if(item.positionStatusCode!=='Release'||item.recruitProjectCode!=='schoolr')return null
    if(item.recruitSubProjectCode==='20271779425607'&&item.positionNatureCode==='fulltime')proof=context('campus',{recruitProjectCode:item.recruitProjectCode,recruitSubProjectCode:item.recruitSubProjectCode,official_project:'2027应届生',positionNatureCode:item.positionNatureCode})
    row=jobCandidate('快手',item.name,(item.workLocationDicts||[]).map(c=>c.name).join('、'),meta.source_url,item.description,item.positionDemand)
  } else if(provider==='pdd') {
    if(meta.graduationYear==='2027'&&item.isVote===true&&item.voteArrange==='inTime')proof=context('campus',{page:'/campus/grad',graduationYear:meta.graduationYear,batchId:item.batchId,recruitType:item.recruitType})
    row=jobCandidate('拼多多',item.name,item.workLocationName,`https://careers.pddglobalhr.com/campus/grad/detail?positionId=${item.id}`,item.jobDuty,item.serveRequirement,item.jobName)
  } else if(provider==='mihoyo') {
    if(item.hireType===1&&item.hireTypeName==='校园招聘'&&item.jobNatureId===1&&item.projectName==='2027届秋招'&&item.status===1)proof=context('campus',{hireType:item.hireType,hireTypeName:item.hireTypeName,projectName:item.projectName,objectName:item.objectName,jobNature:item.jobNature,status:item.status})
    row=jobCandidate('米哈游',item.title,(item.addressDetailList||[]).map(c=>c.addressDetail).join('、'),`https://jobs.mihoyo.com/#/campus/position/${item.id}`,item.description,item.jobRequire,item.competencyType)
  } else if(provider==='futu') {
    if(item.jobType==='campus'&&item.jobNature==='全职'&&item.status==='open')proof=context('campus',{jobType:item.jobType,jobNature:item.jobNature,status:item.status,mokaJobId:item.mokaJobId,original_locations:item.locations})
    row=jobCandidate('富途',item.name,(item.locations||[]).map(chinaLocations).filter(Boolean).join('、'),item.detailUrl,item.jobDescription,'',item.zhinengName)
  } else if(provider==='bilibili') {
    if(item.recruitType===1&&item.positionTypeName==='全职')proof=context('campus',{official_page_type:3,recruitType:item.recruitType,campusProjectId:item.campusProjectId,positionTypeName:item.positionTypeName})
    row=jobCandidate('哔哩哔哩',item.positionName,item.workLocation,`https://jobs.bilibili.com/campus/positions/${item.id}`,item.positionDescription,'',item.postCodeName)
  } else if(provider==='moka') {
    if(meta.official_campus && !/实习|intern/i.test(item.title) && (meta.company==='大疆'||/27届|2027届|应届/.test(item.title)))proof=context('campus',{official_campus:meta.official_campus,project:meta.project,title:item.title})
    row=jobCandidate(meta.company,item.title,item.location,item.source_url,item.description,'',item.category)
  } else if(provider==='nvidia') {
    const locations=Array.isArray(item.jobLocation)?item.jobLocation:[item.jobLocation]
    if(item['@type']==='JobPosting'&&item.employmentType==='FULL_TIME'&&/New College Grad(?:uate)?/i.test(item.title)&&locations.every(l=>l.address?.addressCountry==='China'))proof=context('campus',{graduate_label:item.title,employmentType:item.employmentType,identifier:item.identifier})
    row=jobCandidate('NVIDIA',item.title,locations.map(l=>l?.address?.addressLocality).join('、'),meta.source_url,item.description)
  } else if(provider==='hsbc') {
    if(item.programme==='Graduate Programme'&&item.business==='Technology'&&item.country==='CN')proof=context('campus',{programme:item.programme,business:item.business,closing_date:item.closing_date,country:item.country})
    row=jobCandidate('汇丰科技',item.title,item.location,meta.source_url,item.description)
  } else if(provider==='shein') {
    if(item.jobTypeId==='CAMPUS'&&item.countryId==='CHN')proof=context('campus',{jobTypeId:item.jobTypeId,countryId:item.countryId,jobId:item.jobId})
    row=jobCandidate('SHEIN',item.jobTitle,(item.cityInfos||[]).map(x=>x.cityName).join('、'),item.jobDetailUrl,item.description,'',item.jobCategoryName)
  } else if(provider==='hikvision') {
    if(item.yn===1&&item.batchName==='【2027校园招聘】'&&item.jobNature==='校招应届生')proof=context('campus',{batchId:item.batchId,batchName:item.batchName,jobNature:item.jobNature,yn:item.yn})
    row=jobCandidate('海康威视',item.batchName+item.postAdName,item.workPlace,`https://campushr.hikvision.com/JobDetails.html?batchId=${item.batchId}&id=${item.id}&type=0`,item.postContent,item.postRequire,item.postAdSn)
  } else if(provider==='ctrip') {
    if(meta.kind==='1'&&item.kind==='1'&&item.kindName==='应届校招生'&&/2027届|应届/.test(item.jobTitle))proof=context('campus',{query_kind:'1',query_category:2,official_type:item.kindName,title:item.jobTitle})
    row=jobCandidate('携程',item.jobTitle,item.cityName,`https://careers.ctrip.com/#/campus/job-detail/${item.fromId}`,item.duty,item.requirements,item.jobFamilyGroupName)
  } else if(provider==='sangfor') {
    if(item.channelIds?.includes(101)&&item.channelName?.includes('27届校园招聘')&&item.positionState==='open')proof=context('campus',{channelId:101,channelName:item.channelName,positionState:item.positionState})
    row=jobCandidate('深信服',item.title,meta.location,meta.source_url,item.description,'',item.functionName)
  }
  if(row&&proof){
    const strictEngineering=provider==='hikvision'||provider==='shein'||(provider==='moka'&&meta.company==='大疆')||(provider==='feishu'&&['小鹏','拓竹','影石'].includes(meta.company))
    const hint=[row.title,item.job_function?.name,item.job_category?.name,item.postAdSn,item.jobCategoryName].filter(Boolean).join(' ')
    if(strictEngineering&&(!computing.test(hint)||(physical.test(row.title)&&!/软件|算法|计算|\bAI\b|数据|视觉|芯片/i.test(row.title))||/外派|驻外|海外工作|（海外）|\(海外\)|Austria/i.test(row.title)||(/营销|物流|供应链/.test(row.title)&&!/软件|算法|数据|开发/.test(row.title))))return null
    return {...row,recruitment_context:proof}
  }
  return null
}
