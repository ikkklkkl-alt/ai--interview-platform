import test from 'node:test'
import assert from 'node:assert/strict'
import { setup } from './helpers/setup.js'

test('report none is explicit; generation action POSTs and respects ready result', async () => {
  const calls = []
  let status = 'none'
  const view = await setup('ReportView', {
    get: async () => { calls.push('GET'); return { data: { status, report: {} } } },
    post: async path => { calls.push(path); status = 'ready'; return { data: { report_status: status } } }
  }, ['fetchReport', 'retry', 'status'])
  await view.fetchReport()
  assert.equal(view.status.value, 'none')
  assert.deepEqual(calls, ['GET'])
  view.retry()
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(view.status.value, 'ready')
  assert.deepEqual(calls, ['GET', '/interviews/7/complete', 'GET'])
  view.dispose()
})
test('interview clears load error, retries failed questions, and respects duplicate answer status', async () => {
  let fail = true
  let current = { status: 'failed', questions: [] }
  const posts = []
  const view = await setup('InterviewView', {
    get: async () => { if (fail) throw new Error('offline'); return { data: current } },
    post: async (path, body) => {
      posts.push([path, body])
      if (path.endsWith('/retry')) {
        current = { status: 'in_progress', questions: [] }
        return { data: current }
      }
      return { data: { question_id: 1, status: 'completed' } }
    }
  }, ['fetchSession', 'loadError', 'retryQuestions', 'submitAnswer', 'session', 'drafts'])
  await view.fetchSession()
  assert.equal(view.loadError.value, 'offline')
  fail = false
  await view.fetchSession()
  assert.equal(view.loadError.value, '')
  await view.retryQuestions()
  assert.equal(posts[0][0], '/interviews/7/retry')
  assert.equal(view.session.value.status, 'in_progress')
  const question = { id: 1, answer: { content: ' original\n', status: 'failed' } }
  view.drafts[1] = 'replacement'
  await view.submitAnswer(question)
  assert.deepEqual(posts[1], ['/interviews/7/answers', { question_id: 1, content: ' original\n' }])
  assert.equal(question.answer.status, 'completed')
  assert.ok(view.messages.includes('该回答已评分'))
  view.dispose()
})
test('parse retry uses existing resume endpoint; deletion warns about associated data', async () => {
  const calls = []
  let confirmation
  let updated
  const view = await setup('ResumesView', {
    post: async path => { calls.push(path); return { data: { id: 3, parse_status: 'parsing' } } }
  }, ['retryParse', 'handleDelete'], {
    useResumeStore: () => ({ list: [], upsert: row => { updated = row }, removeResume: async id => calls.push(`delete:${id}`) }),
    ElMessageBox: { confirm: async text => { confirmation = text } }
  })
  await view.retryParse({ id: 3 })
  assert.equal(calls[0], '/resumes/3/retry')
  assert.equal(updated.parse_status, 'parsing')
  await view.handleDelete({ id: 3, filename: 'resume.pdf' })
  assert.match(confirmation, /面试记录和报告.*一并删除/)
  assert.equal(calls[1], 'delete:3')
  assert.match(view.source, /@click="triggerReupload"/)
  view.dispose()
})

for (const kind of ['answer', 'follow-up']) {
  test(`${kind} submission during a poll discards the old snapshot and waits for a fresh GET`, async t => {
    const { createPolling } = await import('../src/utils/polling.js')
    const poll = createPolling()
    t.after(poll.dispose)
    const q = kind === 'answer' ? { id: 10 } : {
      id: 10, answer: { status: 'completed' }, follow_up: { id: 20, status: 'ready' }
    }
    const before = { status: 'in_progress', report_status: 'none', questions: [q] }
    const after = structuredClone(before)
    const scored = kind === 'answer' ? { status: 'completed', content: 'my answer' } :
      { id: 20, status: 'completed', answer_content: 'my answer' }
    after.questions[0][kind === 'answer' ? 'answer' : 'follow_up'] = scored
    let resolveOld, resolveNew
    let reads = 0
    const api = {
      get: () => new Promise(resolve => {
        if (++reads === 1) resolveOld = resolve
        else resolveNew = resolve
      }),
      post: async () => ({ data: { status: 'processing' } })
    }
    const view = await setup('InterviewView', api,
      ['session', 'refreshSession', 'submitAnswer', 'updateFollowUp', 'drafts'], { usePolling: () => poll })
    t.after(view.dispose)
    view.session.value = structuredClone(before)
    const stale = view.refreshSession()
    await Promise.resolve()
    const item = view.session.value.questions[0]
    view.drafts[kind === 'answer' ? 10 : 'follow-up:20'] = 'my answer'
    const submit = kind === 'answer' ? view.submitAnswer(item) : view.updateFollowUp(item)
    await Promise.resolve()
    resolveOld({ data: before })
    await stale
    await new Promise(resolve => setImmediate(resolve))
    assert.equal(reads, 2)
    const status = () => view.session.value.questions[0][kind === 'answer' ? 'answer' : 'follow_up']?.status
    assert.equal(status(), 'processing')
    resolveNew({ data: after })
    await submit
    assert.equal(status(), 'completed')
  })
}

test('registration checks UTF-8 bytes and Unicode character count', async t => {
  const view = await setup('RegisterView', {}, ['rules'])
  t.after(view.dispose)
  const validate = view.rules.password.find(rule => rule.validator).validator
  const errorFor = password => {
    let result
    validate({}, password, error => { result = error })
    return result
  }
  assert.equal(errorFor('中'.repeat(24)), undefined)
  assert.match(errorFor('中'.repeat(25)).message, /72 字节/)
  assert.equal(errorFor('🙂'.repeat(18)), undefined)
  assert.match(errorFor('a'.repeat(65)).message, /64 个字符/)
})
