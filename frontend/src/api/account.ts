import { api, readApiData } from './client'
import type { components } from './schema'

export type Account = components['schemas']['Me']
export type Profile = components['schemas']['ProfileDocument']
export type Experience = components['schemas']['Experience']
type ReturnPath = NonNullable<components['schemas']['EmailActionSubmission']['next_path']>

export function verifyRegistrationPassphrase(passphrase: string) {
  return readApiData(api.POST('/api/v1/auth/registration-access', { body: { passphrase } }))
}

export function requestRegistration(username: string, password: string, registration_token: string) {
  return readApiData(api.POST('/api/v1/auth/register', { body: { username, password, registration_token } }))
}

export function requestPasswordReset(email: string, next_path?: ReturnPath) {
  return readApiData(api.POST('/api/v1/auth/password-reset/request', { body: { email, next_path } }))
}

export function verifyEmail(token: string, password: string) {
  return readApiData(api.POST('/api/v1/auth/email/verify', { body: { token, password } }))
}

export function resetPassword(token: string, password: string) {
  return readApiData(api.POST('/api/v1/auth/password-reset/confirm', { body: { token, password } }))
}

export function signIn(username: string, password: string) {
  return readApiData(api.POST('/api/v1/auth/login', { body: { username, password } }))
}

export function getAuthOptions() {
  return readApiData(api.GET('/api/v1/auth/options'))
}

export function signOut(csrf: string) {
  return readApiData(api.POST('/api/v1/auth/logout', { headers: { 'X-CSRF-Token': csrf } }))
}

export function getAccount() {
  return readApiData(api.GET('/api/v1/me'))
}

export function getProfile(csrf: string, signal?: AbortSignal) {
  return readApiData(api.GET('/api/v1/profile', { signal, headers: { 'X-CSRF-Token': csrf } }))
}

export function saveProfile(profile: Profile, csrf: string) {
  return readApiData(api.PATCH('/api/v1/profile', {
    body: profile,
    headers: { 'X-CSRF-Token': csrf },
  }))
}
