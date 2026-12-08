import { expect, it } from 'vitest'
import { resumeParseNotice } from '../src/components/resumeParsing'

it('explains failure reasons while keeping the editable local preview', () => {
  expect(resumeParseNotice('failed', 'MODEL_INVALID_OUTPUT')).toContain('字段格式')
  expect(resumeParseNotice('failed', 'MODEL_TIMEOUT')).toContain('超时')
  expect(resumeParseNotice('failed', 'RESUME_UNGROUNDED_OUTPUT')).toContain('原文')
  expect(resumeParseNotice('cancelled')).toContain('已取消')
  expect(resumeParseNotice('budget_exceeded')).toContain('额度')
})

it('distinguishes full and partial success without hiding rejected fields', () => {
  expect(resumeParseNotice('succeeded')).toBe('AI 解析完成，请核对下方字段后确认写入档案。')
  expect(resumeParseNotice('succeeded', null, ['major', 'experiences'])).toContain('专业、经历')
  expect(resumeParseNotice('succeeded', null, ['major'])).toContain('保留本地结果')
})
