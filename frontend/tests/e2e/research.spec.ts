import { createServer } from 'node:http'
import type { AddressInfo } from 'node:net'
import { expect, test } from '@playwright/test'
import type { components } from '../../src/api/schema'

test('research events reconnect from the received ID and reload from history', async ({ page }) => {
  const id = 'a3b61fc8-0856-4ad2-a637-857def9c2444'
  const path = `/api/v1/research/runs/${id}`
  const timestamp = '2026-11-27T11:23:00Z'
  const envelope = <T>(data: T) => ({ data, meta: { request_id: 'runtime-browser-test' } })
  let finished = false
  let submitted = false
  let reconnectCursor: string | undefined
  let connections = 0
  const run = (): components['schemas']['ResearchRunSummary'] => ({
    run_id: id, kind: 'runtime_check', status: finished ? 'succeeded' : 'queued',
    status_url: path, events_url: path + '/events', created_at: timestamp,
    deadline_at: '2026-11-27T11:28:00Z', started_at: null,
    finished_at: finished ? timestamp : null, cancel_requested_at: null,
    last_event_id: finished ? 2 : 1, error_code: null,
  })
  function event(seq: number, type: string, status: string, message: string) {
    return `id: ${seq}\nevent: ${type}\ndata: ${JSON.stringify({
      run_id: id, seq, type, status, message, timestamp,
    })}\n\n`
  }
  const queued = event(1, 'run_queued', 'queued', '任务已进入队列。')
  const complete = event(2, 'run_succeeded', 'succeeded', '运行检查完成。')
  const stream = createServer((request, response) => {
    response.writeHead(200, {
      'Content-Type': 'text/event-stream',
      'Cache-Control': 'no-store',
      'Access-Control-Allow-Origin': '*',
    })
    if (finished) return response.end(queued + complete)
    if (connections++ === 0) {
      response.write(`retry: 40\n\n${queued}`)
      return void setTimeout(() => response.end(), 100)
    }
    reconnectCursor = request.headers['last-event-id'] as string | undefined
    finished = true
    response.end(complete)
  })
  await new Promise<void>(resolve => stream.listen(0, '127.0.0.1', resolve))
  const eventsUrl = `http://127.0.0.1:${(stream.address() as AddressInfo).port}/events`

  try {
    await page.route('**/api/v1/me', route => route.fulfill({ json: envelope({
      id, email: 'research@example.com', role: 'user', csrf_token: 'research-session',
    }) }))
    await page.route('**/api/v1/research/options', route => route.fulfill({ json: envelope({ runtime_check_enabled: true }) }))
    await page.route('**/api/v1/research/runs', route => {
      if (route.request().method() === 'POST') {
        expect(route.request().headers()['x-csrf-token']).toBe('research-session')
        expect(route.request().headers()['idempotency-key']).toBeTruthy()
        expect(route.request().postDataJSON()).toEqual({ kind: 'runtime_check' })
        submitted = true
        return route.fulfill({ status: 202, json: envelope(run()) })
      }
      return route.fulfill({ json: envelope({ items: submitted ? [run()] : [] }) })
    })
    await page.route(`**${path}`, route => route.fulfill({ json: envelope(run()) }))
    // The API supplies an on-site path; keep the real reconnecting EventSource,
    // while routing its test transport to the disposable stream server.
    await page.route(`**${path}/events?*`, async route => {
      const upstream = eventsUrl + new URL(route.request().url()).search
      await route.continue({ url: upstream })
    })

    await page.goto('/research')
    await page.getByRole('button', { name: '启动运行检查' }).click()
    const events = page.getByRole('list', { name: '运行事件' })
    await expect(events.getByRole('listitem')).toHaveCount(2)
    await expect(events.getByRole('listitem').first()).toContainText('任务已进入队列。')
    await expect(events.getByRole('listitem').last()).toContainText('运行检查完成。')
    expect(reconnectCursor).toBe('1')
    await page.reload()
    await expect(events.getByRole('listitem')).toHaveCount(2)
    await expect(page.getByRole('combobox', { name: '运行记录' })).toHaveValue(id)
    await expect(page.getByRole('button', { name: '取消任务' })).toHaveCount(0)
    await page.setViewportSize({ width: 390, height: 844 })
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  } finally {
    stream.closeAllConnections()
    await new Promise<void>((resolve, reject) => stream.close(error => error ? reject(error) : resolve()))
  }
})
