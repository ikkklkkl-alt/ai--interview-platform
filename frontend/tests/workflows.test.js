import test from 'node:test'
import assert from 'node:assert/strict'
import { loadMatch, loadReport, nextUnanswered, reportAction, readDrafts, saveDrafts } from '../src/utils/workflows.js'

for (const status of ['completed', 'processing', 'failed']) {
  test(`mount preserves existing ${status} match without POST`, async () => {
    const api = { get: async path => { assert.equal(path, '/jobs/match/7'); return { data: { status } } }, post: () => assert.fail('unexpected POST') }
    assert.equal((await loadMatch(api, 7)).status, status)
  })
}
test('idle match starts once and explicit retry POSTs without an initial GET', async () => {
  const calls = []
  const api = { get: async () => { calls.push('GET'); return { data: { status: 'idle' } } }, post: async () => { calls.push('POST'); return { data: { status: 'processing' } } } }
  await loadMatch(api, 7)
  await loadMatch(api, 7, true)
  assert.deepEqual(calls, ['GET', 'POST', 'POST'])
})
test('GET failures never implicitly create matches or reports', async () => {
  for (const load of [loadMatch, loadReport]) {
    const error = { response: { status: 400 } }
    const api = { get: async () => { throw error }, post: () => assert.fail('unexpected POST') }
    await assert.rejects(load(api, 7), e => e === error)
  }
})
test('failed report is read without mutation; explicit generation retry completes then GETs', async () => {
  const calls = []
  const api = { get: async path => { calls.push(['GET', path]); return { data: { status: 'failed' } } }, post: async path => calls.push(['POST', path]) }
  await loadReport(api, 7)
  await loadReport(api, 7, true)
  assert.deepEqual(calls, [['GET', '/interviews/7/report'], ['POST', '/interviews/7/complete'], ['GET', '/interviews/7/report']])
})
test('skip advances, wraps, and excludes current/processing/completed questions', () => {
  const qs = [{ id: 1 }, { id: 2, answer: { status: 'processing' } }, { id: 3 }, { id: 4, answer: { status: 'completed' } }]
  assert.equal(nextUnanswered(qs, 1).id, 3)
  assert.equal(nextUnanswered(qs, 3).id, 1)
  assert.equal(nextUnanswered([qs[0], qs[1]], 1), undefined)
})
test('report actions respect existing report and interview state', () => {
  for (const report_status of ['ready', 'processing']) assert.equal(reportAction({ report_status, status: 'completed' }, false), 'view')
  assert.equal(reportAction({ report_status: 'failed', status: 'completed' }, true), 'retry')
  assert.equal(reportAction({ report_status: 'none', status: 'in_progress' }, true), 'create')
  assert.equal(reportAction({ report_status: 'none', status: 'in_progress' }, false), null)
  assert.equal(reportAction({ status: 'generating' }, true), null)
})
test('drafts survive reload and tolerate corrupt or inaccessible storage', () => {
  const map = new Map()
  const storage = { getItem: k => map.get(k), setItem: (k, v) => map.set(k, v), removeItem: k => map.delete(k) }
  saveDrafts(storage, 'session1', { 3: 'answer' })
  assert.deepEqual(readDrafts(storage, 'session1'), { 3: 'answer' })
  assert.deepEqual(readDrafts(storage, 'session2'), {})
  saveDrafts(storage, 'session1', {})
  assert.equal(map.size, 0)
  storage.setItem('broken', '{')
  assert.deepEqual(readDrafts(storage, 'broken'), {})
  assert.deepEqual(readDrafts(undefined, 'key'), {})
  assert.doesNotThrow(() => saveDrafts(undefined, 'key', { 1: 'draft' }))
})

test('unstarted report is read as none and only explicit generation POSTs', async () => {
  const calls = []
  const api = { get: async () => { calls.push('GET'); return { data: { status: 'none' } } }, post: async () => { calls.push('POST') } }
  assert.equal((await loadReport(api, 2)).status, 'none')
  assert.deepEqual(calls, ['GET'])
  await loadReport(api, 2, true)
  assert.deepEqual(calls, ['GET', 'POST', 'GET'])
})


test('completed match POST fetches full results after idempotent replay', async () => {
  const matches = [{ direction_code: 'backend', score: 80 }]
  const calls = []
  const api = {
    post: async () => { calls.push('POST'); return { data: { status: 'completed' } } },
    get: async () => { calls.push('GET'); return { data: { status: 'completed', matches } } }
  }
  assert.deepEqual((await loadMatch(api, 7, true)).matches, matches)
  assert.deepEqual(calls, ['POST', 'GET'])
})


test('only explicit match action requests force while initial start preserves idempotency', async () => {
  const flags = []
  const api = {
    get: async () => ({ data: { status: 'idle' } }),
    post: async (path, body, config) => { flags.push(config.params.force); return { data: { status: 'processing' } } }
  }
  await loadMatch(api, 7)
  await loadMatch(api, 7, true)
  assert.deepEqual(flags, [false, true])
})
