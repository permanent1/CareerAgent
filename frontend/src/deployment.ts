export const webBase = import.meta.env.BASE_URL || '/'

// The API contract stays /api/v1; only the deployment prefix changes.
export function deployedPath(path: string, base = webBase) {
  if (!path.startsWith('/') || path.startsWith('//')) throw new Error('需要站内绝对路径')
  return base.replace(/\/$/, '') + path
}
