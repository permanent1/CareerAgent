const technical = /研发|开发|算法|架构|工程师|测试|前端|后端|服务端|客户端|运维|编译器|研究员|数据科学|机器学习|系统软件|嵌入式|图形|SRE|Infra|Engineer|Developer|Scientist|Researcher|Agent|Harness/i
const excluded = /销售|市场运营|产品经理|项目经理|项目管理|学习发展|组织发展|人才发展|供应计划|研发PM|\bHR\b|\bPMO\b|视觉设计|人事|财务|行政|法务|采购|供应商质量|机械结构|硬件结构|商务|投资|声学|热设计|电气|招聘|法务|sales|marketing/i
const cities = ['北京', '上海', '广州', '深圳', '杭州', '南京', '苏州', '成都', '武汉', '西安', '天津', '重庆', '合肥', '长沙', '济南', '青岛', '厦门', '福州', '珠海', '东莞', '佛山', '中山', '宁波', '无锡', '大连', '沈阳', '长春', '哈尔滨', '石家庄', '南昌', '昆明', '贵阳', '南宁', '太原', '兰州', '海口', '乌鲁木齐', '呼和浩特', '乌兰察布', '郑州', '银川', '西宁', '拉萨']
const englishCities = { Beijing: '北京', Shanghai: '上海', Guangzhou: '广州', Shenzhen: '深圳', Hangzhou: '杭州', Nanjing: '南京', Chengdu: '成都', Wuhan: '武汉', Xian: '西安', "Xi'an": '西安', Suzhou: '苏州', Tianjin: '天津', Hefei: '合肥', Wuxi: '无锡', Zhuhai: '珠海', Dongguan: '东莞' }

export function chinaLocations(value) {
  const text = String(value || '').replace(/\b(Beijing|Shanghai|Guangzhou|Shenzhen|Hangzhou|Nanjing|Chengdu|Wuhan|Xian|Xi'an|Suzhou|Tianjin|Hefei|Wuxi|Zhuhai|Dongguan)\b/g, city => englishCities[city])
  // Location comes only from source metadata, never inferred from the JD body.
  if (/海外|美国|新加坡|日本|韩国|英国|马来西亚|印度|香港|台湾|澳门|Singapore|United States|Hong Kong|Taiwan|Japan|India|California|Germany/i.test(text)) return ''
  return cities.filter(city => text.includes(city)).join('、')
}

export function jobCandidate(company, title, location, source, responsibilities, requirements = '', category = '', posted = '') {
  const city = chinaLocations(location)
  if (!title || !city || !technical.test(title + ' ' + category) || excluded.test(title.replace(/校园招聘/g, ''))) return null
  const url = new URL(source)
  if (url.protocol !== 'https:' || url.username || url.password) return null
  const duty = String(responsibilities || '').trim()
  const demand = String(requirements || '').trim()
  if (duty.length + demand.length < 100) return null
  const text = [posted && `发布日期：${posted}`, '岗位职责', duty, demand && '任职要求', demand].filter(Boolean).join('\n')
  if (text.length > 60000) return null
  return { company_name: company, title: title.trim(), location_text: city, source_url: url.href, text }
}

export function technicalTitle(title) {
  return technical.test(title) && !excluded.test(title.replace(/校园招聘/g, ''))
}

export function excludedTitle(title) {
  return excluded.test(title)
}

export function feishuDetailUrl(home, id) {
  if (!/^\d+$/.test(String(id))) throw new Error('无效官方岗位编号')
  const url = new URL(home)
  const prefix = url.pathname.split('/position')[0].replace(/\/$/, '')
  return `${url.origin}${prefix}/position/${id}/detail`
}
