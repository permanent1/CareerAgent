import { expect, it } from 'vitest'
// @ts-expect-error Operational collectors are Node ES modules.
import { additionalCampusCandidate } from '../scripts/additional-campus-rules.mjs'
import { availableEmployers } from '../src/employers'

const duties='负责后端开发、数据库优化和服务稳定性建设。'.repeat(10)
const feishu={id:'123',title:'后端开发工程师',city_list:[{name:'北京'}],description:duties,requirement:'本科2027届',recruit_type:{name:'正式',parent:{name:'校招'}}}
it('uses source recruitment metadata and refuses social or ambiguous internships',()=>{
  const meta={company:'示例',home:'https://example.jobs.feishu.cn/campus/'}
  expect(additionalCampusCandidate('feishu',feishu,meta)).toMatchObject({recruitment_context:{category:'campus'},source_url:'https://example.jobs.feishu.cn/campus/position/123/detail'})
  expect(additionalCampusCandidate('feishu',{...feishu,recruit_type:{name:'正式',parent:{name:'社招'}}},meta)).toBeNull()
  expect(additionalCampusCandidate('feishu',{...feishu,title:'算法实习生'},meta)).toBeNull()
  expect(additionalCampusCandidate('feishu',{...feishu,recruit_type:{name:'实习',parent:{name:'校招'}}},meta)).toBeNull()
  expect(additionalCampusCandidate('feishu',{...feishu,recruit_type:{name:'实习',parent:{name:'校招'}}},{...meta,subject:{id:'one',name:'日常实习',selection:'official_filter'}})?.recruitment_context.category).toBe('daily_internship')
})
it('requires released graduate projects rather than a school homepage alone',()=>{
  const item={name:'后端开发工程师',description:duties,positionDemand:'本科',workLocationDicts:[{name:'北京'}],positionStatusCode:'Release',recruitProjectCode:'schoolr',recruitSubProjectCode:'20271779425607',positionNatureCode:'fulltime'}
  expect(additionalCampusCandidate('kwai',item,{source_url:'https://campus.kuaishou.cn/#/job/123'})?.recruitment_context.category).toBe('campus')
  expect(additionalCampusCandidate('kwai',{...item,positionStatusCode:'Closed'},{source_url:'https://campus.kuaishou.cn/#/job/123'})).toBeNull()
  expect(additionalCampusCandidate('kwai',{...item,recruitSubProjectCode:'unknown'},{source_url:'https://campus.kuaishou.cn/#/job/123'})).toBeNull()
})
it('accepts explicitly offered mainland alternatives without displaying foreign locations',()=>{
  const row=additionalCampusCandidate('futu',{name:'Backend Engineer',jobDescription:duties,locations:['深圳市','香港'],jobType:'campus',jobNature:'全职',status:'open',detailUrl:'https://app.mokahr.com/campus-recruitment/futu/1#/job/123'})
  expect(row?.location_text).toBe('深圳')
  expect(JSON.parse(row.recruitment_context.evidence).original_locations).toEqual(['深圳市','香港'])
  expect(additionalCampusCandidate('nvidia',{'@type':'JobPosting',title:'New College Graduate Engineer',employmentType:'FULL_TIME',description:duties,jobLocation:{address:{addressCountry:'United States',addressLocality:'California'}}},{source_url:'https://nvidia.wd5.myworkdayjobs.com/job/123'})).toBeNull()
})
it('builds company options from actual positive counts only',()=>{
  expect(availableEmployers([{name:'有校招',count:2},{name:'零岗位',count:0}])).toEqual([{value:'有校招',label:'有校招（2）'}])
  expect(availableEmployers([])).toEqual([])
})

it('keeps a campus programme prefix without allowing recruitment staff as technical jobs',()=>{
  const base={batchId:'one',batchName:'【2027校园招聘】',jobNature:'校招应届生',yn:1,workPlace:'杭州市',postContent:duties,postRequire:'计算机专业本科及以上',postAdSn:'软件类',id:'one'}
  expect(additionalCampusCandidate('hikvision',{...base,postAdName:'软件开发工程师'})?.recruitment_context.category).toBe('campus')
  expect(additionalCampusCandidate('hikvision',{...base,postAdName:'技术招聘专员'})).toBeNull()
  expect(additionalCampusCandidate('hikvision',{...base,postAdName:'机械结构开发工程师',postAdSn:'机械类'})).toBeNull()
  const mechanical={...feishu,title:'工艺管理培训生 Trainee',job_function:{name:'研发'}}
  expect(additionalCampusCandidate('feishu',mechanical,{company:'小鹏',home:'https://xiaopeng.jobs.feishu.cn/campus/'})).toBeNull()
})
