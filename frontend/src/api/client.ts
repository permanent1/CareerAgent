import createClient, { type Client } from 'openapi-fetch'
import type { paths } from './schema'
import { webBase } from '../deployment'
import { isMutation, mutationMessage, notify } from '../stores/toasts'

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string,
    message: string,
    public readonly requestId?: string,
  ) {
    super(message)
    this.name = 'ApiError'
  }
}

export function createApiClient(baseUrl = '', fetcher: typeof fetch = fetch) {
  return createClient<paths>({
    baseUrl,
    credentials: 'same-origin',
    fetch: async (input: Request) => {
      const path = new URL(input.url).pathname
      const mutation = isMutation(input.method, path)
      try {
        const response = await fetcher(input)
        if (mutation) {
          if (response.ok) notify(mutationMessage(input.method, path, response.status))
          else {
            const error = await response.clone().json().catch(() => null)
            notify(error?.error?.message || '操作失败，请重试', 'error')
          }
        }
        return response
      } catch (error) {
        if (mutation) notify('网络连接失败，操作尚未确认，请重试', 'error')
        throw error
      }
    },
  })
}

export const api = createApiClient(webBase.replace(/\/$/, ''))

export async function readApiData<T>(task: Promise<{
  data?: { data: T }
  error?: { error?: { code: string; message: string; request_id: string } }
  response: Response
}>): Promise<T> {
  const result = await task.catch(() => {
    throw new ApiError(0, 'CONNECTION_ERROR', '无法连接 API')
  })
  if (result.response.ok && result.data?.data !== undefined) return result.data.data
  const body = result.error?.error
  throw new ApiError(
    result.response.status,
    body?.code ?? 'UNEXPECTED_RESPONSE',
    body?.message ?? 'API 响应异常',
    body?.request_id ?? result.response.headers.get('X-Request-ID') ?? undefined,
  )
}

export async function getServiceStatus(client: Client<paths> = api, signal?: AbortSignal) {
  const data = await readApiData(client.GET('/api/v1/status', { signal }))
  if (data?.status !== 'available' || data.service !== 'careeragent-api') {
    throw new ApiError(200, 'UNEXPECTED_RESPONSE', 'API 响应异常')
  }
  return data
}
