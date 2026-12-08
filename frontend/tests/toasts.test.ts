import { afterEach, expect, it, vi } from 'vitest'
import { createApiClient, readApiData } from '../src/api/client'
import { isMutation, mutationMessage, toasts } from '../src/stores/toasts'

afterEach(() => { toasts.value = []; vi.useRealTimers() })
it('emits one success notification only after a confirmed mutation', async () => {
  vi.useFakeTimers()
  const client = createApiClient('https://example.test', async () => Response.json({ data: { saved: true } }))
  await readApiData(client.PUT('/api/v1/saved-jobs/{job_id}', { params: { path: { job_id: 'sample' } } }))
  expect(toasts.value.map(item => item.text)).toEqual(['已收藏岗位'])
  await vi.advanceTimersByTimeAsync(4000)
  expect(toasts.value).toEqual([])
})
it('shows actual mutation failure rather than claiming success', async () => {
  vi.useFakeTimers()
  const client = createApiClient('https://example.test', async () => Response.json({ error: { message: '版本冲突' } }, { status: 409 }))
  await expect(readApiData(client.DELETE('/api/v1/saved-jobs/{job_id}', { params: { path: { job_id: 'sample' } } }))).rejects.toThrow()
  expect(toasts.value[0]).toMatchObject({ kind: 'error', text: '版本冲突' })
})
it('distinguishes queued tasks from completed work and skips read-only POSTs', () => {
  expect(mutationMessage('POST', '/resumes/id/parse', 202)).toContain('任务已提交')
  expect(isMutation('POST', '/api/v1/learning/graph')).toBe(false)
  expect(isMutation('GET', '/api/v1/jobs')).toBe(false)
})
