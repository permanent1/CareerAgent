import { api, readApiData } from './client'
import type { components } from './schema'

export type ResearchRun = components['schemas']['ResearchRunSummary']
export type ResearchRequest = components['schemas']['ResearchRequest']
export type ResearchReport = components['schemas']['ResearchReportDocument']
export type ResearchSource = components['schemas']['ResearchSource']
export type ResearchEvidence = components['schemas']['ResearchEvidence']
export type QuickAnswer = components['schemas']['QuickAnswer']
export type ResearchStage = 'queue' | 'context' | 'plan' | 'discovery' | 'analysis' | 'observer' | 'report'
export type ResearchEvent = {
  run_id: string
  seq: number
  type: string
  task_id?: string
  status: ResearchRun['status']
  message: string
  error_code?: string
  stage?: ResearchStage | null
  count?: number | null
  timestamp: string
}

export function researchOptions() {
  return readApiData(api.GET('/api/v1/research/options'))
}

export function listResearchRuns() {
  return readApiData(api.GET('/api/v1/research/runs'))
}

export function createResearchRun(csrf: string, key: string, body: ResearchRequest | { kind: 'runtime_check' }) {
  return readApiData(api.POST('/api/v1/research/runs', {
    params: { header: { 'idempotency-key': key, 'X-CSRF-Token': csrf } },
    body,
  }))
}

export function getResearchRun(runId: string) {
  return readApiData(api.GET('/api/v1/research/runs/{run_id}', { params: { path: { run_id: runId } } }))
}

export function cancelResearchRun(runId: string, csrf: string) {
  return readApiData(api.POST('/api/v1/research/runs/{run_id}/cancel', {
    params: { path: { run_id: runId }, header: { 'X-CSRF-Token': csrf } },
  }))
}

export function retryResearchRun(runId: string, csrf: string, key: string) {
  return readApiData(api.POST('/api/v1/research/runs/{run_id}/retry', {
    params: { path: { run_id: runId }, header: { 'X-CSRF-Token': csrf, 'idempotency-key': key } },
  }))
}

export function getResearchReport(runId: string) {
  return readApiData(api.GET('/api/v1/research/runs/{run_id}/report', { params: { path: { run_id: runId } } }))
}

export function getResearchSources(runId: string) {
  return readApiData(api.GET('/api/v1/research/runs/{run_id}/sources', { params: { path: { run_id: runId } } }))
}

export function askJobQuestion(csrf: string, jobId: string, question: string) {
  return readApiData(api.POST('/api/v1/research/answer', {
    params: { header: { 'X-CSRF-Token': csrf } }, body: { job_id: jobId, question },
  }))
}
