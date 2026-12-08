import { describe, expect, it, vi } from 'vitest'
import { ApiError, createApiClient, getServiceStatus } from '../src/api/client'

describe('API client', () => {
  it('uses the versioned route and unwraps the server response', async () => {
    const fetcher = vi.fn<typeof fetch>(async () => Response.json({
      data: { service: 'careeragent-api', status: 'available' },
      meta: { request_id: 'request-1' },
    }))
    const client = createApiClient('https://careeragent.test', fetcher)

    await expect(getServiceStatus(client)).resolves.toEqual({
      service: 'careeragent-api',
      status: 'available',
    })
    const request = fetcher.mock.calls[0]?.[0] as Request
    expect(request.url).toBe('https://careeragent.test/api/v1/status')
    expect(request.credentials).toBe('same-origin')
  })

  it('preserves the API error code and request ID', async () => {
    const client = createApiClient('https://careeragent.test', async () => Response.json({
      error: { code: 'UNAUTHENTICATED', message: 'Sign in', request_id: 'request-2' },
    }, { status: 401 }))

    await expect(getServiceStatus(client)).rejects.toMatchObject({
      name: 'ApiError', status: 401, code: 'UNAUTHENTICATED', requestId: 'request-2',
    })
  })

  it('handles a non-JSON proxy response as an API error', async () => {
    const client = createApiClient('https://careeragent.test', async () => new Response(
      '<html>Bad gateway</html>', { status: 502, headers: { 'content-type': 'text/html' } },
    ))

    await expect(getServiceStatus(client)).rejects.toBeInstanceOf(ApiError)
  })

  it('rejects successful responses that do not satisfy the status contract', async () => {
    const client = createApiClient('https://careeragent.test', async () => Response.json({}))

    await expect(getServiceStatus(client)).rejects.toMatchObject({
      name: 'ApiError', status: 200, code: 'UNEXPECTED_RESPONSE',
    })
  })
})
