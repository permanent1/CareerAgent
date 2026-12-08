import { setTimeout as sleep } from 'node:timers/promises'
import { URLSearchParams } from 'node:url'
import { additionalCampusCandidate } from './additional-campus-rules.mjs'
import { technicalTitle } from './china-job-rules.mjs'

async function begin(page,home,match) {
  const waiting=page.waitForResponse(r=>r.url().includes(match)&&r.request().method()==='POST'&&r.ok(),{timeout:20000})
  await page.goto(home,{waitUntil:'domcontentloaded',timeout:25000})
  const seed=await waiting,headers=await seed.request().allHeaders()
  for(const k of Object.keys(headers))if(k.startsWith(':')||['host','content-length','connection','accept-encoding'].includes(k))delete headers[k]
  return {seed,headers,body:seed.request().postDataJSON()}
}
async function post(page,url,headers,body){const r=await page.request.post(url,{headers,data:body,timeout:20000});if(!r.ok())throw new Error(`官方接口 HTTP ${r.status()}`);return r.json()}
function add(rows,provider,item,meta,limit){const row=additionalCampusCandidate(provider,item,meta);if(row&&[...rows.values()].filter(r=>r.recruitment_context.category===row.recruitment_context.category).length<limit)rows.set(row.source_url,row)}
async function feishu(page,company,home,limit){
  const rows=new Map(),seen=new Set();let {seed}=await begin(page,home,'/search/job/posts')
  let subject
  if(company==='影石'){
    const waiting=page.waitForResponse(r=>r.url().includes('/search/job/posts')&&r.request().method()==='POST'&&r.request().postDataJSON().subject_id_list?.includes('7652669792650037542'),{timeout:15000})
    await page.getByText('日常实习',{exact:true}).first().dispatchEvent('click');seed=await waiting
    subject={id:'7652669792650037542',name:'日常实习',selection:'official_filter'}
  }
  const size=seed.request().postDataJSON().limit
  for(let index=0;index<100;index++){
    const data=await seed.json(),items=data.data?.job_post_list
    if(data.code!==0||!Array.isArray(items))throw new Error('官方校园列表格式异常')
    const fingerprint=items.map(x=>x.id).join(',');if(!items.length||seen.has(fingerprint))break;seen.add(fingerprint)
    for(const item of items)add(rows,'feishu',item,{company,home,subject},limit)
    const next=page.locator('.atsx-pagination-next')
    if(!await next.count()||await next.getAttribute('aria-disabled')==='true')break
    const waiting=page.waitForResponse(async r=>r.url().includes('/search/job/posts')&&r.request().method()==='POST'&&r.request().postDataJSON().offset===(index+1)*size&&await r.json().then(x=>Array.isArray(x.data?.job_post_list)).catch(()=>false),{timeout:15000})
    await next.dispatchEvent('click');seed=await waiting;await sleep(500)
  }
  return [...rows.values()]
}
async function pdd(page,limit){
  const rows=new Map(),{seed,headers,body}=await begin(page,'https://careers.pddglobalhr.com/campus/grad','/position/list')
  for(let pageNo=1;pageNo<=20;pageNo++){
    const data=await post(page,seed.url(),headers,{...body,page:pageNo,pageSize:50})
    if(!data.success||!Array.isArray(data.result?.list))throw new Error('拼多多校园列表不可用')
    for(const item of data.result.list){if(!technicalTitle(item.name))continue
      const detail=await post(page,seed.url().replace('/position/list','/position/detail'),headers,{id:item.id,t:null})
      if(detail.success&&detail.result?.id===item.id)add(rows,'pdd',detail.result,{graduationYear:item.graduationYear},limit)
      await sleep(150)
    }
    if(rows.size>=limit||pageNo*50>=data.result.total||!data.result.list.length)break
    await sleep(500)
  }return [...rows.values()]
}
async function mihoyo(page,limit){
  const rows=new Map(),{seed,headers,body}=await begin(page,'https://jobs.mihoyo.com/#/campus/position','/job/list')
  for(let index=1;index<=20;index++){
    const data=await post(page,seed.url(),headers,{...body,pageNo:index,pageSize:50})
    if(data.code!==0||!Array.isArray(data.data?.list))throw new Error('米哈游校园列表不可用')
    for(const item of data.data.list){if(item.jobNatureId!==1||item.projectName!=='2027届秋招'||!technicalTitle(item.title))continue
      const detail=await post(page,seed.url().replace('/job/list','/job/info'),headers,{id:item.id,channelDetailIds:[1],hireType:1})
      if(detail.code===0&&detail.data?.id===item.id)add(rows,'mihoyo',detail.data,{},limit)
      await sleep(150)
    }
    if(rows.size>=limit||index*50>=data.data.total||!data.data.list.length)break
    await sleep(500)
  }return [...rows.values()]
}
async function futu(page,limit){
  const rows=new Map();await page.goto('https://join.futunn.com/jobs?type=campus',{waitUntil:'domcontentloaded'})
  for(let index=1;index<=20;index++){
    const r=await page.request.get(`https://join.futunn.com/api/jobs?jobTypes=campus&locations=%5B%5D&page=${index}&pageSize=50`,{timeout:15000}),d=await r.json()
    if(!r.ok()||d.code!==0||!Array.isArray(d.data?.list))throw new Error('富途校园列表不可用')
    for(const item of d.data.list)add(rows,'futu',item,{},limit)
    if(rows.size>=limit||index*d.data.pageSize>=d.data.total||!d.data.list.length)break;await sleep(500)
  }return [...rows.values()]
}

async function kwai(page,limit){
  const rows=new Map(),home='https://campus.kuaishou.cn/recruit/campus/e/#/campus/jobs?recruitSubProjectCodes=20271779425607'
  const {seed,headers,body}=await begin(page,home,'/positions/simple')
  for(let index=1;index<=20;index++){
    const d=await post(page,seed.url(),headers,{...body,pageNum:index,pageSize:50})
    if(d.code!==0||!Array.isArray(d.result?.list))throw new Error('快手校园列表不可用')
    for(const item of d.result.list)add(rows,'kwai',item,{source_url:`https://campus.kuaishou.cn/recruit/campus/e/#/campus/job-info/${item.id}`},limit)
    if(rows.size>=limit||index>=d.result.pages||!d.result.list.length)break;await sleep(500)
  }return [...rows.values()]
}
async function sangfor(page,limit){
  const rows=new Map(),{seed,headers,body}=await begin(page,'https://hr.sangfor.com/campucompon/schoolRecruitment','/api/api/Jobs')
  for(let index=1;index<=10;index++){
    const d=await post(page,seed.url(),headers,{...body,page:index,pageSize:50})
    if(d.code!==0||!Array.isArray(d.data?.listData))throw new Error('深信服校园列表不可用')
    for(const item of d.data.listData)add(rows,'sangfor',item,{source_url:`https://hr.sangfor.com/campucompon/Delivery/${item.positionId}`,location:item.workPlaceText||item.locationText},limit)
    if(rows.size>=limit||index*50>=d.data.count||!d.data.listData.length)break;await sleep(500)
  }return [...rows.values()]
}
async function shein(page,limit){
  const rows=new Map(),{seed,headers,body}=await begin(page,'https://careers.shein.cn/All-Jobs?jobTypeId=CAMPUS','/front/jobPage')
  for(let index=1;index<=20;index++){
    const d=await post(page,seed.url(),headers,{...body,current:index,size:50})
    if(d.code!=='0'||!Array.isArray(d.info?.records))throw new Error('SHEIN校园列表不可用')
    for(const item of d.info.records)add(rows,'shein',item,{},limit)
    if(rows.size>=limit||index*d.info.size>=d.info.total||!d.info.records.length)break;await sleep(500)
  }return [...rows.values()]
}
async function hikvision(page,limit){
  const rows=new Map(),{seed,headers}=await begin(page,'https://campushr.hikvision.com/school.html','/getPositionByQuery')
  const original=new URLSearchParams(seed.request().postData())
  for(let index=1;index<=20;index++){
    const form=Object.fromEntries(original);form.pageNum=String(index);form.pageSize='50';form.jobNature='应届生'
    const r=await page.request.post(seed.url(),{headers,form,timeout:20000}),d=await r.json()
    if(!r.ok()||!d.success||!Array.isArray(d.data?.list))throw new Error('海康校园列表不可用')
    for(const item of d.data.list)add(rows,'hikvision',item,{},limit)
    if(rows.size>=limit||index*50>=d.data.total||!d.data.list.length)break;await sleep(500)
  }return [...rows.values()]
}
async function ctrip(page,limit){
  const rows=new Map();let {seed}=await begin(page,'https://careers.ctrip.com/#/campus/jobList?kind=1','/getJobAd')
  for(let index=1;index<=15;index++){
    const d=await seed.json(),body=seed.request().postDataJSON()
    if(d.retCode!=='201'||!Array.isArray(d.retValue?.recruitJobAdList))throw new Error('携程校园列表不可用')
    for(const item of d.retValue.recruitJobAdList)add(rows,'ctrip',item,{kind:'1'},limit)
    if(rows.size>=limit||index*Number(body.pager.size)>=d.retValue.total||!d.retValue.recruitJobAdList.length)break
    const next=page.locator('button.btn-next, .el-pagination .btn-next, .ant-pagination-next').first()
    if(!await next.count()||await next.getAttribute('disabled')!==null||await next.getAttribute('aria-disabled')==='true')break
    const waiting=page.waitForResponse(r=>r.url().includes('/getJobAd')&&r.request().method()==='POST'&&Number(r.request().postDataJSON().pager?.index)===index+1,{timeout:15000})
    await next.click();seed=await waiting;await sleep(500)
  }return [...rows.values()]
}
async function moka(page,company,home,project,limit){
  const rows=new Map();await page.goto(home,{waitUntil:'domcontentloaded',timeout:25000})
  await page.locator('body').filter({hasText:/[0-9]+\s*结果/}).waitFor({timeout:20000})
  await page.locator('a[href*="#/job/"]').first().waitFor({timeout:20000})
  await sleep(300)
  for(let index=0;index<8;index++){
    const links=await page.locator('a[href*="#/job/"]').evaluateAll(ns=>ns.map(n=>({url:n.href,text:n.innerText})))
    for(const link of links){
      if(rows.has(link.url))continue
      const lines=link.text.split('\n').map(s=>s.trim()).filter(Boolean),title=lines.find(s=>!['急','热招','Hot','NEW'].includes(s))
      if(!title||!technicalTitle(title)||/实习|intern/i.test(title))continue
      if(company!=='大疆'&&!/27届|2027届|应届/.test(title))continue
      const detail=await page.context().newPage()
      try{
        await detail.goto(link.url,{waitUntil:'domcontentloaded',timeout:20000})
        await detail.getByText('职位描述',{exact:true}).first().waitFor({timeout:15000})
        const text=await detail.locator('body').innerText(),header=text.split('职位描述')[0]
        const metadata=text.match(/工作地点\s*工作地点\s*([^\n]+)/)?.[1] || ''
        const location=metadata==='-'?header:metadata||header
        const description=text.split('职位描述').slice(1).join('职位描述').split('公司信息')[0].split('最新职位')[0].trim()
        const row=additionalCampusCandidate('moka',{title,location,source_url:link.url,description},{company,official_campus:home,project})
        if(row&&rows.size<limit)rows.set(row.source_url,row)
      }finally{await detail.close()}
      await sleep(250)
      if(rows.size>=limit)break
    }
    if(rows.size>=limit)break
    // Normal public pagination; encrypted transport stays inside the official UI.
    const next=page.locator('button[aria-label="Next page"], button[aria-label="下一页"], li[title="下一页"], .ant-pagination-next').first()
    if(!await next.count()||await next.getAttribute('aria-disabled')==='true'||await next.getAttribute('disabled')!==null||await next.getAttribute('class')?.then(x=>x?.includes('disabled')))break
    const old=links[0]?.url;await next.click();await page.waitForTimeout(1200)
    const fresh=await page.locator('a[href*="#/job/"]').first().getAttribute('href')
    if(fresh&&old?.endsWith(fresh))break
  }return [...rows.values()]
}
const nvidiaSeeds=[
 'China-Shanghai/Applied-AI-Engineer---New-College-Grad-2027_JR2030657',
 'China-Shanghai/Developer-Technology-Engineer---New-College-Graduate-2027_JR2023566',
 'China-Shanghai/GPU-Architect---New-College-Graduate-2027_JR2022870',
 'China-Shanghai/Compute-System-Arch-Engineer--AI-Infra---New-College-Grad-2027_JR2028578',
 'NVIDIA-2027-New-College-Graduate--Deep-Learning-and-High-Performance-Computing-Engineering---China_JR2024107',
]
async function nvidia(page,limit){
  const rows=new Map()
  for(const path of nvidiaSeeds){const source_url=`https://nvidia.wd5.myworkdayjobs.com/en-US/NVIDIAExternalCareerSite/job/${path}`
    try{
      await page.goto(source_url,{waitUntil:'domcontentloaded',timeout:25000})
      await page.locator('script[type="application/ld+json"]').waitFor({state:'attached',timeout:25000})
      const raw=await page.locator('script[type="application/ld+json"]').first().textContent(),item=JSON.parse(raw)
      add(rows,'nvidia',item,{source_url},limit)
    }catch{console.log(JSON.stringify({company:'NVIDIA',unreadable_detail:source_url}))}
    await sleep(400)
  }return [...rows.values()]
}
async function hsbc(page,limit){
  const rows=new Map(),home='https://www.hsbc.com/careers/students-and-graduates/find-a-programme?area-of-interest=cyberdata-analyticsengineering&location=mainland-china&page=1'
  await page.goto(home,{waitUntil:'domcontentloaded',timeout:25000})
  const links=await page.locator('a[href*="apply.careers.hsbc.com/emergingtalent/job/"]').evaluateAll(ns=>[...new Set(ns.map(n=>n.href))])
  for(const source_url of links){const detail=await page.context().newPage();try{
    await detail.goto(source_url,{waitUntil:'domcontentloaded',timeout:25000})
    const text=await detail.locator('body').innerText(),title=await detail.locator('h1').innerText()
    const location=text.match(/Location:[\s\u00a0]*([^\n]+)/)?.[1]||''
    const programme=text.match(/Programme Type:[\s\u00a0]*([^\n]+)/)?.[1]?.trim(),business=text.match(/Business Area:[\s\u00a0]*([^\n]+)/)?.[1]?.trim()
    const closing_date=text.match(/Closing Date:[\s\u00a0]*([^\n]+)/)?.[1]?.trim()
    if(!closing_date||Number.isNaN(Date.parse(closing_date))||Date.parse(closing_date)<Date.now())continue
    add(rows,'hsbc',{title,location:location.replace('Xi’an',"Xi'an"),programme,business,closing_date,country:/\bCN\b/.test(location)?'CN':'',description:text.slice(text.indexOf(title)).split('Apply now')[0]},{source_url},limit)
  }finally{await detail.close()}}
  return [...rows.values()]
}
async function bilibili(page,limit){
  const rows=new Map(),{seed,headers,body}=await begin(page,'https://jobs.bilibili.com/campus/positions?type=3','/position/positionList')
  for(let index=1;index<=15;index++){
    const d=await post(page,seed.url(),headers,{...body,pageNum:index,pageSize:50})
    if(d.code!==0||!Array.isArray(d.data?.list))throw new Error('哔哩哔哩校园列表不可用')
    for(const item of d.data.list)add(rows,'bilibili',item,{},limit)
    if(rows.size>=limit||d.data.list.length<50)break;await sleep(500)
  }return [...rows.values()]
}

export const additionalSources=[
 ['拼多多',pdd],['米哈游',mihoyo],['富途',futu],['哔哩哔哩',bilibili],
 ['MiniMax',(p,n)=>feishu(p,'MiniMax','https://vrfi1sk8a0.jobs.feishu.cn/379481/',n)],
 ['拓竹',(p,n)=>feishu(p,'拓竹','https://bambulab.jobs.feishu.cn/campus/',n)],
 ['小鹏',(p,n)=>feishu(p,'小鹏','https://xiaopeng.jobs.feishu.cn/campus/position/list',n)],
 ['小马智行',(p,n)=>feishu(p,'小马智行','https://ponyai.jobs.feishu.cn/ponycampus',n)],
 ['影石',(p,n)=>feishu(p,'影石','https://arashivision.jobs.feishu.cn/campus/',n)],
 ['快手',kwai],['深信服',sangfor],
 ['大疆',(p,n)=>moka(p,'大疆','https://apply.careers.dji.com/campus-recruitment/dji/143359?locale=zh-CN#/jobs','2027拓疆者校园招聘',n)],
 ['智谱',(p,n)=>moka(p,'智谱','https://app.mokahr.com/campus-recruitment/zphz/148984#/jobs','2027校园招聘',n)],
 ['文远知行',(p,n)=>moka(p,'文远知行','https://app.mokahr.com/campus_apply/jingchi/2137#/jobs','2027校园招聘',n)],
 ['NVIDIA',nvidia],['汇丰科技',hsbc],
 ['SHEIN',shein],
 ['海康威视',hikvision],['携程',ctrip],
 ['月之暗面',(p,n)=>moka(p,'月之暗面','https://app.mokahr.com/apply/moonshot/148506#/jobs?zhineng%5B0%5D=190965&zhineng%5B1%5D=195114&page=1&anchorName=jobsList','官方校园招聘入口指向，逐条核对届别',n)],
]
