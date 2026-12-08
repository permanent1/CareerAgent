import { readonly, shallowRef } from 'vue'
import { getAccount, type Account } from '../api/account'
import { ApiError } from '../api/client'

const currentAccount = shallowRef<Account | null>(null)
let loaded = false
let pending: Promise<void> | undefined
let revision = 0

export const account = readonly(currentAccount)

export function setAccount(value: Account | null) {
  revision++
  currentAccount.value = value
  loaded = true
}

export function restoreAccount(refresh = false) {
  if (loaded && !refresh) return Promise.resolve()
  if (pending) return pending
  const expectedRevision = revision
  pending = getAccount().then(value => {
    if (expectedRevision === revision) setAccount(value)
  }).catch(error => {
    if (expectedRevision === revision && error instanceof ApiError && error.status === 401) {
      setAccount(null)
    }
  }).finally(() => { pending = undefined })
  return pending
}
