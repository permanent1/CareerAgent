export type CompanyFacet = { name: string; count: number }

export function availableEmployers(companies: CompanyFacet[]) {
  return companies.filter(company => company.count > 0).map(company => ({
    value: company.name, label: `${company.name}（${company.count}）`,
  }))
}

// Only companies with visible campus jobs get an official directory entry.
export const campusSites: Record<string, string> = {
  腾讯: 'https://join.qq.com/post.html',
  字节跳动: 'https://jobs.bytedance.com/campus/position',
  华为: 'https://career.huawei.com/cn/campus-recruitment-job-list',
  美团: 'https://zhaopin.meituan.com/web/campus',
  京东: 'https://campus.jd.com/#/jobs',
  小红书: 'https://job.xiaohongshu.com/campus/position',
  小米: 'https://xiaomi.jobs.f.mioffice.cn/campus/',
  网易: 'https://campus.163.com/app/job/position?id=103',
  阿里巴巴: 'https://campus-talent.alibaba.com/campus/position',
  百度: 'https://talent.baidu.com/jobs/list?recruitType=GRADUATE',
  快手: 'https://campus.kuaishou.cn/recruit/campus/e/#/campus/jobs?recruitSubProjectCodes=20271779425607',
  拼多多: 'https://careers.pddglobalhr.com/campus/grad',
  米哈游: 'https://jobs.mihoyo.com/#/campus/position',
  MiniMax: 'https://vrfi1sk8a0.jobs.feishu.cn/379481/',
  哔哩哔哩: 'https://jobs.bilibili.com/campus/positions?type=3',
  携程: 'https://careers.ctrip.com/#/campus/jobList?kind=1',
  大疆: 'https://careers.dji.com/zh-CN/campus',
  智谱: 'https://app.mokahr.com/campus-recruitment/zphz/148984#/jobs',
  拓竹: 'https://bambulab.jobs.feishu.cn/campus/',
  影石: 'https://arashivision.jobs.feishu.cn/campus/',
  富途: 'https://join.futunn.com/jobs?type=campus',
  小鹏: 'https://xiaopeng.jobs.feishu.cn/campus/position/list',
  小马智行: 'https://campus.pony.ai/',
  文远知行: 'https://app.mokahr.com/campus_apply/jingchi/2137#/jobs',
  汇丰科技: 'https://www.hsbc.com/careers/students-and-graduates/find-a-programme?area-of-interest=cyberdata-analyticsengineering&location=mainland-china&page=1',
  NVIDIA: 'https://nvidia.wd5.myworkdayjobs.com/en-US/NVIDIAExternalCareerSite/job/China-Shanghai/Applied-AI-Engineer---New-College-Grad-2027_JR2030657',
  SHEIN: 'https://careers.shein.cn/All-Jobs?jobTypeId=CAMPUS',
  海康威视: 'https://campushr.hikvision.com/school.html',
  深信服: 'https://hr.sangfor.com/campucompon/schoolRecruitment',
}

export const jobCities = ['北京', '上海', '广州', '深圳', '杭州'] as const
