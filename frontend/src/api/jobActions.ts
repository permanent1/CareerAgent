import { api, readApiData } from './client'
import type { components } from './schema'

type Schemas = components['schemas']
export type Application = Schemas['ApplicationItem']
export type Stage = Application['stage']
export type CreateApplication = Schemas['CreateApplication']
export type UpdateApplication = Schemas['UpdateApplication']
export type Subscription = Schemas['SubscriptionItem']
export type CreateSubscription = Schemas['CreateSubscription']
export type Inbox = Schemas['Inbox']
export const stageLabels: Record<Stage, string> = { preparing: '准备投递', submitted: '已投递', assessment: '笔试', interview: '面试', offer: 'Offer', rejected: '未通过', withdrawn: '已撤回', closed: '已结束' }
export const noticeLabels: Record<string, string> = { new: '新增岗位', updated: 'JD 已更新', content_changed: 'JD 已更新', closed_confirmed: '已确认关闭', reopened: '重新开放', removed_suspected: '疑似下架' }
const token = (csrf: string) => ({ 'X-CSRF-Token': csrf })

export const actionState = (job_id: string) => readApiData(api.GET('/api/v1/jobs/{job_id}/actions', { params: { path: { job_id } } }))
export const savedJobs = () => readApiData(api.GET('/api/v1/saved-jobs', { params: { query: { limit: 100 } } }))
export function setSaved(job_id: string, value: boolean, csrf: string) {
  const options = { params: { path: { job_id } }, headers: token(csrf) }
  return readApiData(value ? api.PUT('/api/v1/saved-jobs/{job_id}', options) : api.DELETE('/api/v1/saved-jobs/{job_id}', options))
}
export const listApplications = (archived: boolean, offset: number, limit: number) => readApiData(api.GET('/api/v1/applications', { params: { query: { archived, offset, limit } } }))
export const getApplication = (app_id: string) => readApiData(api.GET('/api/v1/applications/{app_id}', { params: { path: { app_id } } }))
export const createApplication = (body: CreateApplication, csrf: string) => readApiData(api.POST('/api/v1/applications', { body, headers: token(csrf) }))
export const updateApplication = (app_id: string, body: UpdateApplication, csrf: string) => readApiData(api.PATCH('/api/v1/applications/{app_id}', { params: { path: { app_id } }, body, headers: token(csrf) }))
export const listSubscriptions = () => readApiData(api.GET('/api/v1/subscriptions'))
export const createSubscription = (body: CreateSubscription, csrf: string) => readApiData(api.POST('/api/v1/subscriptions', { body, headers: token(csrf) }))
export const updateSubscription = (subscription_id: string, body: Schemas['UpdateSubscription'], csrf: string) => readApiData(api.PATCH('/api/v1/subscriptions/{subscription_id}', { params: { path: { subscription_id } }, body, headers: token(csrf) }))
export const deleteSubscription = (subscription_id: string, csrf: string) => readApiData(api.DELETE('/api/v1/subscriptions/{subscription_id}', { params: { path: { subscription_id } }, headers: token(csrf) }))
export const getNotifications = (unread_only = false, offset = 0) => readApiData(api.GET('/api/v1/notifications', { params: { query: { unread_only, offset } } }))
export const markNotification = (notification_id: string, read: boolean, csrf: string) => readApiData(api.PATCH('/api/v1/notifications/{notification_id}', { params: { path: { notification_id } }, body: { read }, headers: token(csrf) }))
