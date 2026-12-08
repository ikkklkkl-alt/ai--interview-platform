import test from 'node:test'
import assert from 'node:assert/strict'
import { createPinia, setActivePinia } from 'pinia'
import { useAuthStore } from '../src/stores/auth.js'
import { useResumeStore } from '../src/stores/resume.js'
import { api, getErrorMessage } from '../src/api/index.js'

test('switching accounts clears resumes and rejects late updates from the previous session', async t => {
  const entries = new Map()
  const previousStorage = Object.getOwnPropertyDescriptor(globalThis, 'localStorage')
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: {
    getItem: key => entries.get(key) ?? null,
    setItem: (key, value) => entries.set(key, value),
    removeItem: key => entries.delete(key)
  } })
  t.after(() => {
    if (previousStorage) Object.defineProperty(globalThis, 'localStorage', previousStorage)
    else delete globalThis.localStorage
  })
  setActivePinia(createPinia())
  const auth = useAuthStore()
  const resumes = useResumeStore()
  auth.setSession({ access_token: 'token-a', user: { id: 1 } })
  const version = resumes.sessionVersion
  const old = { id: 1, filename: 'A.pdf' }
  resumes.upsert(old, version)
  assert.deepEqual(resumes.list, [old])
  const requests = []
  t.mock.method(api, 'get', () => new Promise((resolve, reject) => requests.push({ resolve, reject })))
  const first = resumes.fetchList()
  auth.logout()
  assert.deepEqual(resumes.list, [])
  auth.setSession({ access_token: 'token-b', user: { id: 2 } })
  const second = resumes.fetchList()
  requests[0].resolve({ data: [old] })
  await first
  resumes.upsert(old, version)
  assert.deepEqual(resumes.list, [])
  assert.equal(resumes.loading, true)
  requests[1].reject(new Error('offline'))
  await assert.rejects(second, /offline/)
  assert.deepEqual(resumes.list, [])
  assert.equal(resumes.loading, false)
})

test('validation errors show FastAPI messages as plain text', () => {
  const error = { response: { data: { detail: [{ msg: '密码过长', input: 'sensitive' }] } } }
  assert.equal(getErrorMessage(error), '密码过长')
})
