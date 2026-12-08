import { execFileSync } from 'node:child_process'
import { readFileSync, writeFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import openapiTS, { astToString } from 'openapi-typescript'

const backend = fileURLToPath(new URL('../../backend/', import.meta.url))
const output = new URL('../src/api/schema.d.ts', import.meta.url)
const document = JSON.parse(execFileSync('uv', ['run', '--locked', 'python', '-m', 'app.export_openapi'], {
  cwd: backend,
  encoding: 'utf8',
}))
const types = '// Generated from FastAPI. Run npm run api:generate to update.\n' +
  astToString(await openapiTS(document))

if (process.argv.includes('--check')) {
  if (readFileSync(output, 'utf8').replaceAll('\r\n', '\n') !== types) {
    console.error('OpenAPI types are out of date. Run npm run api:generate.')
    process.exitCode = 1
  }
} else {
  writeFileSync(output, types, 'utf8')
}
