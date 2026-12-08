const reasons: Record<string, string> = {
  MODEL_INVALID_OUTPUT: '模型返回的部分字段格式不符合要求',
  MODEL_TIMEOUT: '模型响应超时',
  MODEL_UNAVAILABLE: '模型服务暂时无法连接',
  MODEL_RATE_LIMITED: '模型服务限流',
  MODEL_PROVIDER_ERROR: '模型服务返回错误',
  MODEL_RESPONSE_UNAVAILABLE: '模型响应读取失败',
  MODEL_BUDGET_EXCEEDED: '本次模型额度已用完',
  MODEL_CALL_ALREADY_RECORDED: '上次模型请求已发出，未能恢复结果',
  RESUME_UNGROUNDED_OUTPUT: '模型提取内容未通过原文核验',
  RESUME_SECTIONS_UNAVAILABLE: '未识别到可发送的履历章节',
  RESUME_AI_CONSENT_REQUIRED: '第三方简历处理授权已撤回',
  RUN_TIMEOUT: '后台任务执行超时',
}
const fields: Record<string, string> = {
  school: '学校', major: '专业', education_level: '学历', graduation_year: '毕业年份',
  work_experience_months: '经验月数', education_background: '教育背景', professional_skills: '专业技能',
  academic_achievements: '学术成果', awards: '获奖荣誉', self_evaluation: '个人评价',
  experiences: '经历', skills: '技能',
}

export function resumeParseNotice(status: string, code?: string | null, discarded: string[] = []) {
  if (status === 'succeeded') {
    if (discarded.length) {
      const labels = [...new Set(discarded.map(key => fields[key] || '其他字段'))].join('、')
      return `AI 解析已完成。${labels}的部分提取未通过原文核验，已保留本地结果；请核对后确认。`
    }
    return 'AI 解析完成，请核对下方字段后确认写入档案。'
  }
  const reason = status === 'cancelled' ? '已取消 AI 解析'
    : status === 'budget_exceeded' ? '本次模型额度已用完'
      : reasons[code || ''] || '后台解析失败'
  return `${reason}。已保留本地解析预览，可编辑后确认，或重新进行 AI 提取。`
}
