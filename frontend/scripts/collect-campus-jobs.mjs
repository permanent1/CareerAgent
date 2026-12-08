/* global structuredClone */
import { chromium } from 'playwright'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { setTimeout as sleep } from 'node:timers/promises'
import { campusCandidate } from './campus-job-rules.mjs'
import { additionalSources } from './additional-campus.mjs'

const directory = new URL('../../.collection/campus/', import.meta.url)
await mkdir(new URL('companies/', directory), { recursive: true })
const limit = Number(process.env.CAREERAGENT_JOBS_PER_CATEGORY || 150)
if (!Number.isInteger(limit) || limit < 1 || limit > 500) throw new Error('每类岗位上限必须为1～500')
const only = process.env.CAREERAGENT_COMPANIES?.split(',')
const browser = await chromium.launch(), report = [], all = new Map()

async function start(page, home, match, accept = () => true) {
  const waiting = page.waitForResponse(async r => r.url().includes(match) && r.request().method() === 'POST' && r.ok()
    && await r.json().then(accept).catch(() => false), { timeout: 20000 })
  await page.goto(home, { waitUntil: 'domcontentloaded', timeout: 25000 })
  const seed = await waiting
  const headers = await seed.request().allHeaders()
  for (const key of Object.keys(headers)) if (key.startsWith(':') || ['host','content-length','connection','accept-encoding'].includes(key)) delete headers[key]
  return { seed, headers }
}
async function posted(page, seed, headers, body, url = seed.url()) {
  const response = await page.request.post(url, { data: body, headers, timeout: 15000 })
  if (!response.ok()) throw new Error(`官方列表 HTTP ${response.status()}`)
  return response.json()
}
function insert(rows, provider, items, selection = '') {
  for (const item of items) {
    const row = campusCandidate(provider, item, selection)
    if (row && [...rows.values()].filter(x => x.recruitment_context.category === row.recruitment_context.category).length < limit) rows.set(row.source_url, row)
  }
}
async function byte(page) {
  const rows = new Map()
  for (const project of ['日常实习', 'ByteIntern', '2027届校园招聘']) {
    let { seed } = await start(page, 'https://jobs.bytedance.com/campus/position', '/search/job/posts', b => Array.isArray(b.data?.job_post_list))
    const selected = page.waitForResponse(async r => r.url().includes('/search/job/posts') && r.request().method() === 'POST'
      && r.request().postDataJSON().subject_id_list?.length && await r.json().then(b => Array.isArray(b.data?.job_post_list)).catch(() => false), { timeout: 15000 })
    await page.getByText(project, { exact: true }).first().dispatchEvent('click')
    seed = await selected
    const original = seed.request().postDataJSON()
    let current = seed
    for (let index = 0; index < 60; index++) {
      const data = await current.json(), items = data.data?.job_post_list
      if (data.code !== 0 || !Array.isArray(items)) throw new Error('字节校招数据格式错误')
      if (!items.length) break
      insert(rows, 'byte', items)
      const category = { 日常实习: 'daily_internship', ByteIntern: 'conversion_internship', '2027届校园招聘': 'campus' }[project]
      if ([...rows.values()].filter(x => x.recruitment_context.category === category).length >= limit) break
      const next = page.locator('.atsx-pagination-next')
      if (await next.getAttribute('aria-disabled') === 'true') break
      const waiting = page.waitForResponse(async r => r.url().includes('/search/job/posts') && r.request().method() === 'POST'
        && r.request().postDataJSON().offset === (index + 1) * original.limit
        && await r.json().then(b => Array.isArray(b.data?.job_post_list)).catch(() => false), { timeout: 15000 })
      await next.dispatchEvent('click'); current = await waiting
      await sleep(500)
    }
    console.log(JSON.stringify({ company: '字节跳动', project, candidates: rows.size }))
  }
  return [...rows.values()]
}
async function native(page, provider) {
  const rows = new Map()
  const home = { huawei:'https://career.huawei.com/cn/campus-recruitment-job-list', meituan:'https://zhaopin.meituan.com/web/position',
    jd:'https://campus.jd.com/#/jobs', xhs:'https://job.xiaohongshu.com/campus/position' }[provider]
  const match = { huawei:'/getJobPage', meituan:'/getJobList', jd:'/position/page', xhs:'/pageQueryPosition' }[provider]
  for (const selection of provider === 'meituan' ? ['1','2','6'] : provider === 'jd' ? ['present'] : ['']) {
    const {seed,headers} = await start(page, home + (provider === 'meituan' ? `?hiringType=4_${selection}` : ''), match)
    const original = seed.request().postDataJSON(), seen = new Set()
    for (let index = 0; index < 40; index++) {
      const body = structuredClone(original)
      if (provider === 'huawei') { body.jobType='CR';body.curPage=index+1;body.pageSize=50 }
      if (provider === 'meituan') { body.page={pageNo:index+1,pageSize:50};body.jobType=[{code:'4',subCode:[selection]}];body.typeCode=[selection] }
      if (provider === 'jd') { body.pageIndex=index;body.pageSize=50 }
      if (provider === 'xhs') { body.pageNum=index+1;body.pageSize=50;body.recruitType='campus';body.jobProjects=['campus_autumn_27'] }
      const data=await posted(page,seed,headers,body), items=provider === 'huawei' ? data.data?.result : provider === 'jd' ? data.body?.items : data.data?.list
      if (!Array.isArray(items)) throw new Error('校园招聘列表格式错误')
      if (!items.length) break
      const fingerprint=items.map(x=>x.advertisementId||x.jobUnionId||x.publishId||x.positionId).join(',')
      if(seen.has(fingerprint))break
      seen.add(fingerprint)
      if(provider==='huawei'){
        for(const item of items){
          if(item.scenarioName!=='应届生'||item.categoryName!=='研发类')continue
          if(/详见岗位意向/.test((item.mainBusiness||'')+(item.jobRequire||''))){
            const url=new URL(seed.url());url.pathname=url.pathname.replace('/getJobPage','/getPositionIntentionList')
            const result=await posted(page,seed,headers,{jobId:item.jobId},url.href)
            if(result.status!=='SUCCESS'||!Array.isArray(result.data))throw new Error('华为公开岗位意向不可用')
            const intentions=result.data.filter(x=>x.jobId===item.jobId && x.jobResponsibilities && x.jobDemand)
            // Preserve every returned direction under the official shared advertisement.
            // Do not count one grouped advertisement as many invented detail URLs.
            item.mainBusiness=intentions.map(x=>`${x.positionIntention}\n${x.jobResponsibilities}`).join('\n\n')
            item.jobRequire=intentions.map(x=>`${x.positionIntention}\n${x.jobDemand}`).join('\n\n')
          }
        }
      }
      insert(rows,provider,items,provider==='xhs'?'campus_autumn_27':selection)
      if(provider==='meituan' && [...rows.values()].filter(x=>x.recruitment_context.category===({1:'campus',2:'conversion_internship',6:'daily_internship'}[selection])).length>=limit)break
      if(provider!=='meituan' && rows.size>=limit)break
      if(items.length<50)break
      await sleep(500)
    }
  }
  return [...rows.values()]
}
async function tencent(page) {
  const rows = new Map()
  const {seed,headers} = await start(page,'https://join.qq.com/post.html','/searchPosition')
  const original=seed.request().postDataJSON()
  for(let index=1;index<=25;index++){
    const body={...original,projectMappingIdList:[1,104,14],pageIndex:index,pageSize:50}
    const response=await posted(page,seed,headers,body)
    const items=response.data?.positionList
    if(response.status!==0)throw new Error('腾讯校招列表请求失败')
    if(!items || !items.length)break
    if(!Array.isArray(items))throw new Error('腾讯校招列表格式错误')
    for(const item of items){
      if(item.positionFamily!==2)continue
      const category=['4','12'].includes(String(item.projectId))?'daily_internship':'campus'
      if([...rows.values()].filter(x=>x.recruitment_context.category===category).length>=limit)continue
      const detail=await page.request.get(`https://join.qq.com/api/v1/jobDetails/getJobDetailsByPostId?postId=${item.postId}`,{headers,timeout:15000})
      if(!detail.ok())throw new Error(`腾讯校招详情 HTTP ${detail.status()}`)
      const result=await detail.json(), data=result.data
      if(result.status!==0||!data||String(data.postId)!==String(item.postId))continue
      insert(rows,'tencent',[{...item, projectId:data.projectId, projectName:data.projectName, recruitLabelName:data.recruitLabelName,
        workCities:(data.workCityList||[]).join('、'),workResponsibilities:data.desc,workRequirements:data.request}])
      await sleep(200)
    }
    if(['campus','daily_internship'].every(category=>[...rows.values()].filter(x=>x.recruitment_context.category===category).length>=limit))break
    if(index%3===0)console.log(JSON.stringify({company:'腾讯',pages:index,candidates:rows.size}))
    await sleep(400)
  }
  return [...rows.values()]
}
async function xiaomi(page) {
  const rows=new Map(), seen=new Set()
  let {seed}=await start(page,'https://xiaomi.jobs.f.mioffice.cn/campus/','/search/job/posts')
  // Let the public page sign its own pagination requests; do not replay signatures.
  for(let index=0;index<100;index++){
    const data=await seed.json(),items=data.data?.job_post_list
    if(data.code!==0||!Array.isArray(items))throw new Error('小米校园列表不可用')
    const fingerprint=items.map(x=>x.id).join(',')
    if(!items.length||seen.has(fingerprint))break
    seen.add(fingerprint);insert(rows,'xiaomi',items)
    if(rows.size>=limit)break
    const next=page.locator('.atsx-pagination-next')
    if(await next.getAttribute('aria-disabled')==='true')break
    const waiting=page.waitForResponse(async r=>r.url().includes('/search/job/posts')&&r.request().method()==='POST'
      &&r.request().postDataJSON().offset===(index+1)*10&&await r.json().then(d=>Array.isArray(d.data?.job_post_list)).catch(()=>false),{timeout:15000})
    await next.dispatchEvent('click');seed=await waiting;await sleep(600)
    if(index%10===0)console.log(JSON.stringify({company:'小米',pages:index+2,candidates:rows.size}))
  }
  return [...rows.values()]
}
async function netease(page) {
  const rows=new Map(),project='网易互联网2027届校园招聘'
  await page.goto('https://campus.163.com/app/job/position?id=103',{waitUntil:'domcontentloaded'})
  const navigation=await page.request.get('https://campus.163.com/api/campuspc/project/navigation/list',{timeout:15000})
  const projects=await navigation.json()
  if(!navigation.ok()||projects.code!==200||!projects.data?.find(x=>x.title==='应届生')?.children?.some(x=>x.title===project&&x.link==='https://campus.163.com/app/job/position?id=103'))throw new Error('网易应届项目未经确认')
  for(let index=1;index<=20;index++){
    const response=await page.request.get(`https://campus.163.com/api/campuspc/position/getJobList?pageSize=50&currentPage=${index}&projectId=103`,{timeout:15000})
    const data=await response.json()
    if(!response.ok()||data.code!==200||!Array.isArray(data.data?.list))throw new Error('网易校园列表不可用')
    insert(rows,'netease',data.data.list,project)
    if(rows.size>=limit||index>=data.data.pages||!data.data.list.length)break
    await sleep(600)
  }
  return [...rows.values()]
}
async function alibaba(page) {
  const rows=new Map()
  const {seed,headers}=await start(page,'https://campus-talent.alibaba.com/campus/position?batchId=100000760001','/position/search',d=>d.success===true)
  const original=seed.request().postDataJSON()
  for(const batchId of [100000760001,100000560002]){
    const category=batchId===100000760001?'campus':'daily_internship',seen=new Set()
    for(let index=1;index<=30;index++){
      const data=await posted(page,seed,headers,{...original,batchId,pageIndex:index,pageSize:50}),items=data.content?.datas
      if(!data.success||!Array.isArray(items))throw new Error('阿里校园列表不可用')
      const fingerprint=items.map(x=>x.id).join(',')
      if(!items.length||seen.has(fingerprint))break
      seen.add(fingerprint);insert(rows,'alibaba',items)
      if([...rows.values()].filter(x=>x.recruitment_context.category===category).length>=limit||index*50>=data.content.totalCount)break
      await sleep(600)
    }
  }
  return [...rows.values()]
}
const sources = [['字节跳动',byte],['华为',p=>native(p,'huawei')],['美团',p=>native(p,'meituan')],['京东',p=>native(p,'jd')],['小红书',p=>native(p,'xhs')],['腾讯',tencent],['小米',xiaomi],['网易',netease],['阿里巴巴',alibaba],...additionalSources.map(([name,collect])=>[name,p=>collect(p,limit)])]
let cursor=0
async function worker(){for(;;){const source=sources[cursor++];if(!source)break;const[company,collect]=source;if(only&&!only.includes(company))continue
  const context=await browser.newContext({locale:'zh-CN'}), page=await context.newPage(), entry={company,observed_at:new Date().toISOString()}
  try{const jobs=await collect(page);entry.count=jobs.length;entry.categories=jobs.reduce((v,r)=>(v[r.recruitment_context.category]=(v[r.recruitment_context.category]||0)+1,v),{})
    await writeFile(new URL(`companies/${encodeURIComponent(company)}.json`,directory),JSON.stringify({...entry,jobs},null,2))
    for(const row of jobs)all.set(row.source_url,{...row,observed_at:entry.observed_at})
  }catch(e){entry.error=e.message.split('\n')[0]}finally{await context.close()}
  report.push(entry);console.log(JSON.stringify(entry))
}}
try{await Promise.all([worker(),worker()])}finally{await browser.close()}
// Merge only other successfully collected campus files, never the legacy social feed.
for(const[company]of sources){if(only&&!only.includes(company)){try{const e=JSON.parse(await readFile(new URL(`companies/${encodeURIComponent(company)}.json`,directory),'utf8'));for(const r of e.jobs)all.set(r.source_url,{...r,observed_at:e.observed_at})}catch{/* no previous campus batch */}}}
await writeFile(new URL('feed.json',directory),JSON.stringify({collected_at:new Date().toISOString(),jobs:[...all.values()]}))
await writeFile(new URL('report.json',directory),JSON.stringify(report,null,2))
console.log(JSON.stringify({campus_jobs:all.size,companies:report.length}))
if(report.some(r=>r.error))process.exitCode=1
