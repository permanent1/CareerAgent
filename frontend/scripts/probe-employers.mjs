/* global document */
import { chromium } from 'playwright'
import { mkdir, writeFile } from 'node:fs/promises'
import { employers } from './employers.mjs'

// Read public pages only; no login, CAPTCHA handling or applicant data.
const directory = new URL('../../.collection/', import.meta.url)
await mkdir(directory, { recursive: true })
const browser = await chromium.launch()
const selected = process.env.CAREERAGENT_PROBE_INDICES?.split(',').map(Number)
let cursor = 0
async function worker() {
  for (;;) {
    const index = cursor++
    if (index >= employers.length) return
    if (selected && !selected.includes(index)) continue
    const [company, url] = employers[index]
    const page = await browser.newPage()
    const payloads = []
    const pending = []
    page.on('response', response => {
      if (!/json/.test(response.headers()['content-type'] || '') || !/job|post|position|recruit|career|search/i.test(response.url()) || /csrf|user\/|catfront|sentry|myworkdaycdn/.test(response.url())) return
      pending.push(response.json().then(body => {
        payloads.push({ url: response.url(), method: response.request().method(), request: response.request().postData(), body })
      }).catch(() => {}))
    })
    let status, error
    try {
      status = (await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 18000 }))?.status()
      await page.waitForTimeout(4500)
      const secondary = {
        3: 'https://zhaopin.jd.com/web/job/job_list',
        5: 'https://app.mokahr.com/apply/moonshot/148506#/jobs',
        9: 'https://jobs.mihoyo.com/#/jobs',
        10: 'https://vrfi1sk8a0.jobs.feishu.cn/index/',
        11: 'https://careers.trip.com/#/social-recruitment',
        12: 'https://jobs.bilibili.com/social/positions',
        14: 'https://careers.tencent.com/zh-cn/recruit.html',
        15: 'https://career.huawei.com/reccampportal/portal5/campus-recruitment.html',
        16: 'https://apply.careers.dji.com/social-recruitment/dji/170070#/jobs',
        17: 'https://www.insta360.com/cn/jobs',
        18: 'https://careers.bambulab.com/',
        20: 'https://hr.163.com/job-list.html',
        21: 'https://app.mokahr.com/apply/shein/',
        23: 'https://careers.pony.ai/',
        24: 'https://app.mokahr.com/apply/jingchi/2138#/',
        26: 'https://careers.aliyun.com/off-campus/position-list?lang=zh',
        27: 'https://talent.taotian.com/off-campus/position-list',
        28: 'https://talent.antgroup.com/off-campus/position-list',
        30: 'https://www.unitree.com/cn/position',
      }[index]
      if (secondary) {
        status = (await page.goto(secondary, { waitUntil: 'domcontentloaded', timeout: 18000 }))?.status()
        await page.waitForTimeout(5000)
      }
    } catch (e) { error = e.message.split('\n')[0] }
    const text = await page.locator('body').innerText({ timeout: 2000 }).catch(() => '')
    const links = await page.evaluate(() => [...document.querySelectorAll('a[href]')].map(a => ({ url: a.href, text: a.innerText.trim() })).filter(a => a.text || /jobs|moka|feishu|recruit|career|greenhouse/.test(a.url))).catch(() => [])
    await Promise.allSettled(pending)
    await writeFile(new URL(`${index}.json`, directory), JSON.stringify({ company, url, final_url: page.url(), status, error, text, links, payloads }, null, 2))
    console.log(JSON.stringify({ index, company, status, final_url: page.url(), characters: text.length, payloads: payloads.map(p => p.url).slice(0, 6), error }))
    await page.close()
  }
}
try { await Promise.all([worker(), worker(), worker()]) }
finally { await browser.close() }
