import { api, readApiData } from './client'
import type { components } from './schema'

type Schemas = components['schemas']
export type JobSearch = Schemas['JobQuery']
export type JobSort = JobSearch['sort']
export type JobView = JobSearch['view']
export type JobSummary = Schemas['JobSummary']
export type JobDetail = Schemas['JobDetail']
export type JobSnapshot = Schemas['SnapshotDetail']
export type JobHistory = Schemas['JobHistory']
export type JobsResult = Schemas['JobPage']
export type SavedSearch = Schemas['SavedSearchItem']

export function getJobs(query: JobSearch, csrf?: string, signal?: AbortSignal) {
  return readApiData(api.GET('/api/v1/jobs', {
    params: { query, header: { 'X-CSRF-Token': csrf } }, signal,
  }))
}

export function getJob(id: string, csrf?: string, signal?: AbortSignal) {
  return readApiData(api.GET('/api/v1/jobs/{job_id}', {
    params: { path: { job_id: id }, header: { 'X-CSRF-Token': csrf } }, signal,
  }))
}

export function getJobHistory(id: string, csrf?: string, signal?: AbortSignal) {
  return readApiData(api.GET('/api/v1/jobs/{job_id}/history', {
    params: { path: { job_id: id }, header: { 'X-CSRF-Token': csrf } }, signal,
  }))
}

export function getJobSnapshot(id: string, snapshotId: string, csrf?: string, signal?: AbortSignal) {
  return readApiData(api.GET('/api/v1/jobs/{job_id}/snapshots/{snapshot_id}', {
    params: { path: { job_id: id, snapshot_id: snapshotId }, header: { 'X-CSRF-Token': csrf } }, signal,
  }))
}

export function importJob(body: Schemas['ImportJob'], csrf: string) {
  return readApiData(api.POST('/api/v1/job-imports', { body, headers: { 'X-CSRF-Token': csrf } }))
}

export function getSavedSearches(csrf: string, signal?: AbortSignal) {
  return readApiData(api.GET('/api/v1/saved-searches', { signal, headers: { 'X-CSRF-Token': csrf } }))
}

export function saveSearch(name: string, filters: JobSearch, csrf: string) {
  return readApiData(api.POST('/api/v1/saved-searches', {
    body: { name, filters }, headers: { 'X-CSRF-Token': csrf },
  }))
}

export function deleteSavedSearch(id: string, csrf: string) {
  return readApiData(api.DELETE('/api/v1/saved-searches/{search_id}', {
    params: { path: { search_id: id } }, headers: { 'X-CSRF-Token': csrf },
  }))
}
