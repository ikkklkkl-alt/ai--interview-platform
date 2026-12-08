import test from 'node:test'
import assert from 'node:assert/strict'
import { createInterviewRequest, answerContent } from '../src/utils/workflows.js'

const params = { resume_id: 7, direction_code: 'backend', question_count: 6 }
test('uncertain failures reuse UUID and confirmed result resets it', async () => {
  const keys = []
  let fail = true
  const api = { post: async (path, body, config) => {
    assert.equal(path, '/interviews')
    assert.deepEqual(body, params)
    keys.push(config.headers['Idempotency-Key'])
    if (fail) throw new Error('timeout')
    return { data: { id: 42 } }
  } }
  const request = createInterviewRequest(api)
  await assert.rejects(request.create(params))
  fail = false
  assert.equal((await request.create(params)).id, 42)
  await request.create(params)
  assert.equal(keys[0], keys[1])
  assert.notEqual(keys[1], keys[2])
  assert.match(keys[0], /^[\da-f]{8}-[\da-f]{4}-4[\da-f]{3}-[89ab][\da-f]{3}-[\da-f]{12}$/i)
  assert.ok(keys.every(key => key.length <= 128))
})
test('changing any creation parameter or explicit reset discards uncertain key', async () => {
  const keys = []
  const api = { post: async (_path, _body, config) => {
    keys.push(config.headers['Idempotency-Key'])
    throw new Error('offline')
  } }
  const request = createInterviewRequest(api)
  for (const changed of [params, { ...params, resume_id: 8 }, { ...params, direction_code: 'frontend' }, { ...params, question_count: 4 }]) {
    await assert.rejects(request.create(changed))
  }
  request.reset()
  await assert.rejects(request.create({ ...params, question_count: 4 }))
  assert.equal(new Set(keys).size, 5)
})
test('malformed success remains uncertain and retains creation key', async () => {
  const keys = []
  const request = createInterviewRequest({ post: async (_path, _body, config) => {
    keys.push(config.headers['Idempotency-Key'])
    return { data: {} }
  } })
  await assert.rejects(request.create(params))
  await assert.rejects(request.create(params))
  assert.equal(keys[0], keys[1])
})
test('retry sends immutable original content verbatim', () => {
  assert.equal(answerContent({ answer: { content: '  original\n' } }, 'changed draft'), '  original\n')
  assert.equal(answerContent({}, '  new answer\n'), 'new answer')
})

test('HTTP origins can create an interview with a random UUID when randomUUID is unavailable', async t => {
  const getRandomValues = globalThis.crypto.getRandomValues.bind(globalThis.crypto)
  t.mock.getter(globalThis, 'crypto', () => ({ getRandomValues }))
  const keys = []
  const request = createInterviewRequest({ post: async (_path, _body, config) => {
    keys.push(config.headers['Idempotency-Key'])
    return { data: { id: 42 } }
  } })
  await request.create(params)
  await request.create(params)
  assert.notEqual(keys[0], keys[1])
  assert.match(keys[0], /^[\da-f]{8}-[\da-f]{4}-4[\da-f]{3}-[89ab][\da-f]{3}-[\da-f]{12}$/i)
})
