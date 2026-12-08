import { describe, expect, it } from 'vitest'
import { deployedPath } from '../src/deployment'
import { createApiClient, getServiceStatus } from '../src/api/client'

describe('deployment beneath an existing site', () => {
  it('keeps API, downloads and event streams within the project prefix', async () => {
    expect(deployedPath('/api/v1/research/runs/run/events', '/careeragent/')).toBe('/careeragent/api/v1/research/runs/run/events')
    expect(deployedPath('/api/v1/resumes/id/file', '/')).toBe('/api/v1/resumes/id/file')
    expect(() => deployedPath('//another.example/path', '/careeragent/')).toThrow()
    let requested = ''
    const client = createApiClient('https://example.com/careeragent', async request => {
      requested = (request as Request).url
      return Response.json({ data: { service: 'careeragent-api', status: 'available' } })
    })
    await getServiceStatus(client)
    expect(requested).toBe('https://example.com/careeragent/api/v1/status')
  })
})
