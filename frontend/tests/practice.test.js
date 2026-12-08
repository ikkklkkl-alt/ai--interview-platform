import test from 'node:test'
import assert from 'node:assert/strict'
import { setup } from './helpers/setup.js'
import { prepareProfile } from '../src/utils/resumeProfile.js'

const question = (status = 'ready') => ({
  id: 1, answer: { content: 'main answer', status: 'completed', score: 82, evaluation: null },
  follow_up: { id: 1, question_id: 1, content: 'Why?', target: 'Explain tradeoffs', status, answer_content: null }
})
const interview = q => ({ status: 'in_progress', report_status: 'none', overall_score: 82, questions: [q] })
const exposed = ['session', 'drafts', 'fetchSession', 'updateFollowUp', 'reportMode', 'reportWaiting', 'followUpReadonly', 'generateReport', 'submittingFollowUpId', 'activeNames']
const storage = () => {
  const map = new Map()
  return { getItem: key => map.get(key), setItem: (key, value) => map.set(key, value), removeItem: key => map.delete(key) }
}

test('follow-up drafts restore separately from main drafts; polling retains ready drafts and observes follow-up/report processing', async t => {
  const sessionStorage = storage()
  sessionStorage.setItem('interview-drafts:1:7', JSON.stringify({ 1: 'old main draft', 'follow-up:1': 'practice draft' }))
  const current = interview(question())
  let polls = 0
  let stops = 0
  const view = await setup('InterviewView', { get: async () => ({ data: structuredClone(current) }) }, exposed, {
    window: { sessionStorage },
    usePolling: () => ({ run: fn => fn(), start: () => { polls++ }, stop: () => { stops++ } })
  })
  t.after(view.dispose)
  await view.fetchSession()
  assert.equal(view.drafts[1], undefined)
  assert.equal(view.drafts['follow-up:1'], 'practice draft')
  assert.equal(view.reportMode.value, 'create')
  assert.equal(view.reportWaiting.value, false)
  view.activeNames.value = ['1']
  current.questions.push({ id: 2 })
  await view.fetchSession()
  assert.deepEqual(view.activeNames.value, ['1']) // Newly offered practice stays visible.
  current.questions.pop()
  current.questions[0].follow_up.status = 'processing'
  await view.fetchSession()
  assert.equal(polls, 1)
  assert.equal(view.reportWaiting.value, true)
  assert.equal(view.drafts['follow-up:1'], 'practice draft') // No confirmed answer content yet.
  current.questions[0].follow_up.answer_content = 'accepted practice'
  current.questions[0].follow_up.status = 'completed'
  await view.fetchSession()
  assert.equal(view.drafts['follow-up:1'], undefined)
  assert.equal(view.reportWaiting.value, false)
  current.report_status = 'processing'
  await view.fetchSession()
  assert.equal(polls, 2)
  assert.equal(view.followUpReadonly.value, true)
  assert.equal(view.reportMode.value, 'view')
  current.report_status = 'ready'
  current.status = 'completed'
  await view.fetchSession()
  assert.equal(view.followUpReadonly.value, true)
  assert.ok(stops >= 3)
})

test('follow-up submission preserves drafts on failure, then uses contract and keeps main score unchanged', async t => {
  const current = interview(question())
  const calls = []
  let fail = true
  const view = await setup('InterviewView', {
    get: async () => ({ data: current }),
    post: async (path, body) => {
      calls.push([path, body])
      if (fail) throw new Error('offline')
      return { data: { status: 'processing', answer_content: body.content } }
    }
  }, exposed)
  t.after(view.dispose)
  await view.fetchSession()
  view.drafts['follow-up:1'] = ' practice answer\n '
  await view.updateFollowUp(view.session.value.questions[0])
  assert.equal(view.drafts['follow-up:1'], ' practice answer\n ')
  fail = false
  await view.updateFollowUp(view.session.value.questions[0])
  assert.deepEqual(calls[1], ['/interviews/7/follow-ups/1/answer', { content: 'practice answer' }])
  assert.equal(view.drafts['follow-up:1'], undefined)
  assert.equal(current.questions[0].follow_up.status, 'processing')
  assert.equal(current.questions[0].answer.score, 82)
  assert.equal(current.overall_score, 82)
})

test('failed follow-up retries exact immutable content and respects already-completed response', async t => {
  const current = interview(question('failed'))
  current.questions[0].follow_up.answer_content = ' original\n answer '
  const calls = []
  const view = await setup('InterviewView', {
    get: async () => ({ data: current }),
    post: async (path, body) => { calls.push([path, body]); return { data: { status: 'completed', score: 90 } } }
  }, exposed)
  t.after(view.dispose)
  await view.fetchSession()
  view.drafts['follow-up:1'] = 'replacement'
  await view.updateFollowUp(view.session.value.questions[0])
  assert.deepEqual(calls, [['/interviews/7/follow-ups/1/answer', { content: ' original\n answer ' }]])
  assert.equal(current.questions[0].follow_up.status, 'completed')
  assert.equal(current.questions[0].follow_up.score, 90)
  assert.equal(current.questions[0].answer.score, 82)
  await view.updateFollowUp(view.session.value.questions[0])
  assert.equal(calls.length, 1)
})

test('failed follow-up without persisted original content cannot submit a replacement draft', async t => {
  const current = interview(question('failed'))
  const view = await setup('InterviewView', {
    get: async () => ({ data: current }), post: () => assert.fail('unexpected POST')
  }, exposed)
  t.after(view.dispose)
  await view.fetchSession()
  view.drafts['follow-up:1'] = 'replacement'
  await view.updateFollowUp(view.session.value.questions[0])
  assert.equal(view.drafts['follow-up:1'], 'replacement')
})

test('pending follow-up submission prevents duplicate submission, skip and report generation', async t => {
  const current = interview(question())
  let resolvePost
  const calls = []
  const view = await setup('InterviewView', {
    get: async () => ({ data: current }),
    post: async path => {
      calls.push(path)
      return new Promise(resolve => { resolvePost = resolve })
    }
  }, exposed)
  t.after(view.dispose)
  await view.fetchSession()
  view.drafts['follow-up:1'] = 'answer'
  const first = view.updateFollowUp(view.session.value.questions[0])
  assert.equal(view.reportWaiting.value, true)
  await view.updateFollowUp(view.session.value.questions[0])
  await view.updateFollowUp(view.session.value.questions[0], true)
  await view.generateReport()
  assert.deepEqual(calls, ['/interviews/7/follow-ups/1/answer'])
  resolvePost({ data: { status: 'processing', answer_content: 'answer' } })
  await first
  assert.equal(view.submittingFollowUpId.value, null)
})

test('skip uses its endpoint, keeps draft on request failure and clears draft after confirmed skip', async t => {
  const current = interview(question())
  let fail = true
  const calls = []
  const view = await setup('InterviewView', {
    get: async () => ({ data: current }),
    post: async (path, body) => {
      calls.push([path, body])
      if (fail) throw new Error('offline')
      return { data: { status: 'skipped' } }
    }
  }, exposed)
  t.after(view.dispose)
  await view.fetchSession()
  view.drafts['follow-up:1'] = 'unfinished'
  await view.updateFollowUp(view.session.value.questions[0], true)
  assert.equal(view.drafts['follow-up:1'], 'unfinished')
  fail = false
  await view.updateFollowUp(view.session.value.questions[0], true)
  assert.deepEqual(calls[1], ['/interviews/7/follow-ups/1/skip', undefined])
  assert.equal(view.drafts['follow-up:1'], undefined)
  assert.equal(current.questions[0].follow_up.status, 'skipped')
})

test('report ignores unfinished optional practice, waits for processing/submitting practice, and locks practice after generation', async t => {
  const current = interview(question('processing'))
  const calls = []
  const view = await setup('InterviewView', {
    get: async () => ({ data: current }),
    post: async path => { calls.push(path); return { data: { report_status: 'processing' } } }
  }, exposed)
  t.after(view.dispose)
  await view.fetchSession()
  await view.generateReport()
  assert.deepEqual(calls, [])
  view.session.value.questions[0].follow_up.status = 'ready'
  view.drafts['follow-up:1'] = 'optional draft'
  view.submittingFollowUpId.value = 1
  await view.generateReport()
  assert.deepEqual(calls, [])
  view.submittingFollowUpId.value = null
  await view.generateReport()
  assert.deepEqual(calls, ['/interviews/7/complete'])
  assert.equal(view.followUpReadonly.value, true)
  assert.equal(view.drafts['follow-up:1'], 'optional draft')
  await view.updateFollowUp(view.session.value.questions[0])
  await view.updateFollowUp(view.session.value.questions[0], true)
  assert.equal(calls.length, 1)
})

test('follow-up controls cannot mutate completed sessions or processing reports, including failed answers', async t => {
  const current = interview(question('failed'))
  current.questions[0].follow_up.answer_content = 'original'
  const view = await setup('InterviewView', {
    get: async () => ({ data: structuredClone(current) }), post: () => assert.fail('unexpected POST')
  }, exposed)
  t.after(view.dispose)
  for (const [status, report_status] of [['completed', 'failed'], ['in_progress', 'processing'], ['in_progress', 'ready']]) {
    current.status = status
    current.report_status = report_status
    await view.fetchSession()
    assert.equal(view.followUpReadonly.value, true)
    await view.updateFollowUp(view.session.value.questions[0])
    await view.updateFollowUp(view.session.value.questions[0], true)
  }
})

test('explicit rematching starts a new match and reads complete results', async t => {
  const calls = []
  const view = await setup('MatchView', {
    get: async path => { calls.push(['GET', path]); return { data: { status: 'completed', matches: [{ direction_code: 'frontend', score: 90 }] } } },
    post: async path => { calls.push(['POST', path]); return { data: { status: 'completed' } } }
  }, ['startMatch', 'result'], { useResumeStore: () => ({ byId: () => ({ parse_status: 'completed' }) }) })
  t.after(view.dispose)
  await view.startMatch()
  assert.deepEqual(calls, [['POST', '/jobs/match/3'], ['GET', '/jobs/match/3']])
  assert.equal(view.result.value.matches[0].score, 90)
})

test('conflict refresh honors persisted follow-up answer and removes only its obsolete draft', async t => {
  const current = interview(question())
  const view = await setup('InterviewView', {
    get: async () => ({ data: current }),
    post: async () => {
      current.questions[0].follow_up = { ...current.questions[0].follow_up, status: 'completed', answer_content: 'already accepted' }
      throw { response: { status: 409 }, message: 'conflict' }
    }
  }, exposed)
  t.after(view.dispose)
  await view.fetchSession()
  view.drafts['follow-up:1'] = 'replacement'
  view.drafts[2] = 'another main draft'
  await view.updateFollowUp(view.session.value.questions[0])
  assert.equal(view.session.value.questions[0].follow_up.answer_content, 'already accepted')
  assert.equal(view.drafts['follow-up:1'], undefined)
  assert.equal(view.drafts[2], 'another main draft')
})

test('profile draft survives failed save/reopen; full parsed profile PATCH updates detail and store without dropping other fields', async t => {
  const parsed = {
    name: 'Ada', email: 'ada@example.com', education: [{ school: 'School' }], city: 'Shanghai',
    skills: ['Vue'], projects: [{ name: 'App', role: 'Developer', description: 'Before', tech_stack: ['Vue'], highlights: ['Delivered'], extra: 'keep' }],
    work_experience: [{ company: 'Co', title: 'Engineer', start_date: '2020', description: 'Before', achievements: ['Launch'] }],
    certificates: ['Cert'], target_directions: ['frontend'], strengths: ['careful'], additional: { keep: true }
  }
  let current = { id: 3, parse_status: 'completed', parsed_data: parsed }
  let fail = true
  let updated
  const calls = []
  const view = await setup('ResumesView', {
    get: async () => ({ data: current }),
    patch: async (path, body) => {
      calls.push([path, body])
      if (fail) throw new Error('offline')
      current = { ...current, parsed_data: body }
      return { data: current }
    }
  }, ['openDetail', 'editProfile', 'saveProfile', 'detail', 'profileDrafts', 'profileError', 'editingProfile', 'profileSaved'], {
    useResumeStore: () => ({ list: [], upsert: row => { updated = row } })
  })
  t.after(view.dispose)
  await view.openDetail({ id: 3 })
  view.editProfile()
  view.profileDrafts[3].skills = [' Vue ', '', 'JavaScript']
  view.profileDrafts[3].projects[0].description = 'After'
  view.profileDrafts[3].work_experience[0].achievements = [' New achievement ']
  assert.equal(parsed.projects[0].description, 'Before')
  await view.saveProfile(prepareProfile(view.profileDrafts[3]))
  assert.equal(view.profileError.value, 'offline')
  assert.equal(view.editingProfile.value, true)
  await view.openDetail({ id: 3 })
  view.editProfile()
  assert.equal(view.profileDrafts[3].projects[0].description, 'After')
  fail = false
  await view.saveProfile(prepareProfile(view.profileDrafts[3]))
  assert.equal(calls[1][0], '/resumes/3/profile')
  assert.deepEqual(calls[1][1], {
    ...parsed, skills: ['Vue', 'JavaScript'], projects: [{ ...parsed.projects[0], description: 'After' }],
    work_experience: [{ ...parsed.work_experience[0], achievements: ['New achievement'] }]
  })
  assert.deepEqual(view.detail.value.parsed_data, calls[1][1])
  assert.deepEqual(updated, current)
  assert.equal(view.profileDrafts[3], undefined)
  assert.equal(view.editingProfile.value, false)
  assert.equal(view.profileSaved.value, true)
})
