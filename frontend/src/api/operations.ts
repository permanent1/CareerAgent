import { api, readApiData } from './client'
import type { components } from './schema'

type Schema = components['schemas']
export type Feedback = Schema['FeedbackItem']
export type FeedbackInput = Schema['UserFeedbackInput']
export type JobReview = Schema['JobReview']
export type Source = Schema['SourceItem']
export type Resource = Schema['ResourceItem']
export type Audit = Schema['AuditItem']
export type Dashboard = Schema['OpsDashboard']
export type ManagedUser = Schema['ManagedUser']
export type DeletionStatus = Schema['DeletionStatus']
const csrfHeader = (csrf: string) => ({ 'X-CSRF-Token': csrf })

export const managedUsers = (q: string, page: number) => readApiData(api.GET('/api/v1/admin/users', { params: { query: { q, page, page_size: 20 } } }))
export const editManagedUser = (identifier: string, body: Schema['EditManagedUser'], csrf: string) => readApiData(api.PATCH('/api/v1/admin/users/{identifier}', { params: { path: { identifier } }, body, headers: csrfHeader(csrf) }))

export const verifyJobs = (body: Schema['JobVerification'], csrf: string) => readApiData(api.POST('/api/v1/admin/job-verifications', { body, headers: csrfHeader(csrf) }))

export const myFeedback = (offset: number) => readApiData(api.GET('/api/v1/feedback', { params: { query: { offset } } }))
export const sendFeedback = (body: FeedbackInput, csrf: string) => readApiData(api.POST('/api/v1/feedback', { body, headers: csrfHeader(csrf) }))
export const feedbackQueue = (offset: number) => readApiData(api.GET('/api/v1/admin/feedback', { params: { query: { offset } } }))
export const reviewFeedback = (identifier: string, body: Schema['FeedbackReview'], csrf: string) => readApiData(api.PATCH('/api/v1/admin/feedback/{identifier}', { params: { path: { identifier } }, body, headers: csrfHeader(csrf) }))
export const sources = () => readApiData(api.GET('/api/v1/admin/sources'))
export const setSource = (identifier: string, body: Schema['SourceChange'], csrf: string) => readApiData(api.PATCH('/api/v1/admin/sources/{identifier}', { params: { path: { identifier } }, body, headers: csrfHeader(csrf) }))
export const reviewJobs = (q: string, offset: number) => readApiData(api.GET('/api/v1/admin/jobs', { params: { query: { q, offset } } }))
export const reviewJob = (identifier: string) => readApiData(api.GET('/api/v1/admin/jobs/{identifier}', { params: { path: { identifier } } }))
export const correctJob = (identifier: string, body: Schema['JobCorrection'], csrf: string) => readApiData(api.PATCH('/api/v1/admin/jobs/{identifier}', { params: { path: { identifier } }, body, headers: csrfHeader(csrf) }))
export const resources = (offset: number) => readApiData(api.GET('/api/v1/admin/resources', { params: { query: { offset } } }))
export const setResource = (identifier: string, body: Schema['ResourceReview'], csrf: string) => readApiData(api.PATCH('/api/v1/admin/resources/{identifier}', { params: { path: { identifier } }, body, headers: csrfHeader(csrf) }))
export const audit = (offset: number) => readApiData(api.GET('/api/v1/admin/audit', { params: { query: { offset } } }))
export const dashboard = () => readApiData(api.GET('/api/v1/admin/dashboard'))
export const exportAccount = () => readApiData(api.GET('/api/v1/account/export'))
export const requestDeletion = (body: Schema['DeleteAccount'], csrf: string) => readApiData(api.POST('/api/v1/account/delete-request', { body, headers: csrfHeader(csrf) }))
export const statusOfDeletion = (identifier: string, token: string) => readApiData(api.GET('/api/v1/account/delete-request/{identifier}', {
  params: { path: { identifier }, header: { 'X-Deletion-Token': token } },
}))

export function trackOfficialClick(job_id: string) {
  void api.POST('/api/v1/events/official-application-click', { body: { job_id }, keepalive: true }).catch(() => undefined)
}
