import { api, readApiData } from './client'
import type { components } from './schema'

type Schemas = components['schemas']
export type Skill = Schemas['SkillInfo']
export type SkillNode = Schemas['SkillNode']
export type SkillGraph = Schemas['SkillGraph']
export type SkillDetail = Schemas['SkillDetail']
export type LearningTarget = Schemas['Target']
export type ProgressChange = Schemas['ProgressChange']
export type PracticeAnswer = Schemas['Answer']
export type Plan = Schemas['Plan']
export type PlanSummary = Schemas['PlanSummary']
export type PlanCreate = Schemas['PlanCreate']
export type TutorHistory = Schemas['TutorHistory']
export type TutorThread = Schemas['TutorThread']
export type TutorTurn = Schemas['TutorTurn']

const token = (csrf: string) => ({ 'X-CSRF-Token': csrf })

export const getCatalog = () => readApiData(api.GET('/api/v1/learning/catalog'))
export const getGraph = (body: LearningTarget, csrf: string) => readApiData(api.POST('/api/v1/learning/graph', { body, headers: token(csrf) }))
export const getSkill = (skill_id: string) => readApiData(api.GET('/api/v1/learning/skills/{skill_id}', { params: { path: { skill_id } } }))
export const saveProgress = (skill_id: string, body: ProgressChange, csrf: string) => readApiData(api.PATCH('/api/v1/learning/skills/{skill_id}/progress', { params: { path: { skill_id } }, body, headers: token(csrf) }))
export const submitPractice = (question_id: string, body: PracticeAnswer, csrf: string) => readApiData(api.POST('/api/v1/learning/questions/{question_id}/attempts', { params: { path: { question_id } }, body, headers: token(csrf) }))
export const fileFeedback = (skill_id: string, body: Schemas['FeedbackInput'], csrf: string) => readApiData(api.POST('/api/v1/learning/skills/{skill_id}/feedback', { params: { path: { skill_id } }, body, headers: token(csrf) }))
export const editSkill = (skill_id: string, body: Schemas['CurriculumChange'], csrf: string) => readApiData(api.PATCH('/api/v1/learning/admin/skills/{skill_id}', { params: { path: { skill_id } }, body, headers: token(csrf) }))
export const listFeedback = (csrf: string) => readApiData(api.GET('/api/v1/learning/admin/feedback', { headers: token(csrf) }))
export const resolveFeedback = (feedback_id: string, csrf: string, reason?: string) => readApiData(api.POST('/api/v1/learning/admin/feedback/{feedback_id}/resolve', { params: { path: { feedback_id } }, body: reason ? { reason } : undefined, headers: token(csrf) }))
export const getPlans = () => readApiData(api.GET('/api/v1/learning/plans'))
export const getPlan = (plan_id: string) => readApiData(api.GET('/api/v1/learning/plans/{plan_id}', { params: { path: { plan_id } } }))
export const createPlan = (body: PlanCreate, csrf: string) => readApiData(api.POST('/api/v1/learning/plans', { body, headers: token(csrf) }))
export const updatePlan = (plan_id: string, body: Schemas['PlanUpdate'], csrf: string) => readApiData(api.PATCH('/api/v1/learning/plans/{plan_id}', { params: { path: { plan_id } }, body, headers: token(csrf) }))
export const regeneratePlan = (plan_id: string, body: Schemas['Regenerate'], csrf: string) => readApiData(api.POST('/api/v1/learning/plans/{plan_id}/regenerate', { params: { path: { plan_id } }, body, headers: token(csrf) }))
export const listSessions = (skill_id: string) => readApiData(api.GET('/api/v1/learning/skills/{skill_id}/sessions', { params: { path: { skill_id } } }))
export const startSession = (skill_id: string, csrf: string) => readApiData(api.POST('/api/v1/learning/skills/{skill_id}/sessions', { params: { path: { skill_id } }, headers: token(csrf) }))
export const getSession = (session_id: string, before?: number) => readApiData(api.GET('/api/v1/learning/tutor/{session_id}', { params: { path: { session_id }, query: { before } } }))
export const sendTutor = (session_id: string, body: TutorTurn, csrf: string) => readApiData(api.POST('/api/v1/learning/tutor/{session_id}/messages', { params: { path: { session_id } }, body, headers: token(csrf) }))
