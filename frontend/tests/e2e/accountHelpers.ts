import { expect, type APIRequestContext } from '@playwright/test'

export const invitation = 'synthetic-browser-invitation'
export const canRegister = Boolean(process.env.CAREERAGENT_TEST_DATABASE_URL && process.env.CAREERAGENT_TEST_REGISTRATION_HASH)

export async function registerUsername(request: APIRequestContext, username: string, password: string) {
  const access = await request.post('/api/v1/auth/registration-access', { data: { passphrase: invitation } })
  expect(access.status()).toBe(200)
  const registration_token = (await access.json()).data.registration_token
  const registered = await request.post('/api/v1/auth/register', { data: { username, password, registration_token } })
  expect(registered.status()).toBe(201)
}
