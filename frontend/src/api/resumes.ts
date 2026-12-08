import { api, readApiData } from './client'
import { deployedPath } from '../deployment'
import type { components } from './schema'

type Schemas = components['schemas']
export type ResumeDetail = Schemas['ResumeDetail']
export type ResumeSummary = Schemas['ResumeSummary']
export type ResumePreview = Schemas['ResumePreview']
export type ResumeConfirm = Schemas['ResumeConfirm']
export type PersonalSkill = Schemas['PersonalSkill']
export type MatchResult = Schemas['MatchResult']

const session = (csrf: string) => ({ 'X-CSRF-Token': csrf })

export const loadResumes = (csrf: string) => readApiData(api.GET('/api/v1/resumes', { headers: session(csrf) }))
export const loadSkills = (csrf: string) => readApiData(api.GET('/api/v1/profile/skills', { headers: session(csrf) }))

export const parseResumeAI = (id: string, csrf: string) => readApiData(api.POST('/api/v1/resumes/{resume_id}/parse', {
  params: { path: { resume_id: id } }, body: { allow_external_model: true }, headers: session(csrf),
}))

export const importResume = (text: string, csrf: string) => readApiData(api.POST('/api/v1/resumes', {
  body: { text }, headers: session(csrf),
}))

export const uploadResume = (file: File, csrf: string) => readApiData(api.POST('/api/v1/resumes/pdf', {
  body: '', bodySerializer: () => file,
  headers: { ...session(csrf), 'Content-Type': 'application/pdf', 'X-File-Name': encodeURIComponent(file.name) },
}))

export const loadResume = (id: string, csrf: string) => readApiData(api.GET('/api/v1/resumes/{resume_id}', {
  params: { path: { resume_id: id } }, headers: session(csrf),
}))

export const confirmResume = (id: string, body: ResumeConfirm, csrf: string) => readApiData(api.POST('/api/v1/resumes/{resume_id}/confirm', {
  params: { path: { resume_id: id } }, body, headers: session(csrf),
}))

export const removeResume = (id: string, csrf: string) => readApiData(api.DELETE('/api/v1/resumes/{resume_id}', {
  params: { path: { resume_id: id } }, headers: session(csrf),
}))

export async function downloadResume(id: string, name: string, csrf: string) {
  const response = await fetch(deployedPath(`/api/v1/resumes/${encodeURIComponent(id)}/file`), { headers: session(csrf), credentials: 'same-origin' })
  if (!response.ok) throw new Error('无法下载简历，请重新登录或稍后重试。')
  const url = URL.createObjectURL(await response.blob())
  const link = document.createElement('a')
  link.href = url
  link.download = name
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export const addPersonalSkill = (name: string, csrf: string) => readApiData(api.POST('/api/v1/profile/skills', {
  body: { name }, headers: session(csrf),
}))
export const removePersonalSkill = (id: string, csrf: string) => readApiData(api.DELETE('/api/v1/profile/skills/{skill_id}', {
  params: { path: { skill_id: id } }, headers: session(csrf),
}))

export const analyzeMatch = (id: string, csrf: string) => readApiData(api.POST('/api/v1/jobs/{job_id}/match', {
  params: { path: { job_id: id } }, headers: session(csrf),
}))
export const loadMatchHistory = (id: string, csrf: string) => readApiData(api.GET('/api/v1/jobs/{job_id}/match', {
  params: { path: { job_id: id } }, headers: session(csrf),
}))
