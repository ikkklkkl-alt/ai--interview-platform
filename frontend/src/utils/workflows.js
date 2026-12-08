export async function loadMatch(api, id, retry = false) {
  const path = `/jobs/match/${id}`
  if (!retry) {
    const { data } = await api.get(path)
    if (data.status !== 'idle') return data
  }
  const { data } = await api.post(path, undefined, { params: { force: retry } })
  // POST 只返回状态；任务已完成（包括幂等重放）时还需读取完整匹配列表。
  if (data.status === 'completed') return (await api.get(path)).data
  return data
}

export async function loadReport(api, id, retry = false) {
  if (retry) await api.post(`/interviews/${id}/complete`)
  const { data } = await api.get(`/interviews/${id}/report`)
  return data
}

export function nextUnanswered(questions, currentId) {
  const index = questions.findIndex(q => String(q.id) === String(currentId))
  return [...questions.slice(index + 1), ...questions.slice(0, Math.max(index, 0))]
    .find(q => !q.answer)
}

export function reportAction(session, allScored) {
  if (['ready', 'processing'].includes(session?.report_status)) return 'view'
  if (session?.report_status === 'failed') return 'retry'
  if (session?.status === 'in_progress' && allScored) return 'create'
  return null
}

export function readDrafts(storage, key) {
  try {
    const value = JSON.parse(storage.getItem(key) || '{}')
    if (!value || typeof value !== 'object' || Array.isArray(value)) return {}
    return Object.fromEntries(Object.entries(value).filter(([, text]) => typeof text === 'string'))
  } catch { return {} }
}

export function saveDrafts(storage, key, drafts) {
  try {
    if (Object.keys(drafts).length) storage.setItem(key, JSON.stringify(drafts))
    else storage.removeItem(key)
  } catch { /* Storage may be unavailable or full; keep the in-memory draft. */ }
}

function createRequestId() {
  const crypto = globalThis.crypto
  if (crypto.randomUUID) return crypto.randomUUID()
  // getRandomValues is also available on HTTP origins such as a LAN address.
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  bytes[6] = (bytes[6] & 0x0f) | 0x40
  bytes[8] = (bytes[8] & 0x3f) | 0x80
  const hex = Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('')
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join('-')
}

/** Keep the same creation key until the outcome is known or parameters change. */
export function createInterviewRequest(api, uuid = createRequestId) {
  let attempt = null
  const reset = () => { attempt = null }
  const create = async (params) => {
    const fingerprint = JSON.stringify([params.resume_id, params.direction_code, params.question_count])
    if (!attempt || attempt.fingerprint !== fingerprint) attempt = { fingerprint, key: uuid() }
    const current = attempt
    const { data } = await api.post('/interviews', { ...params }, {
      headers: { 'Idempotency-Key': current.key }
    })
    if (data?.id == null) throw new Error('创建结果不完整，请重试确认面试状态')
    if (attempt === current) reset()
    return data
  }
  return { create, reset }
}

export function answerContent(question, draft) {
  // Existing answers are immutable, including original whitespace.
  return question.answer ? question.answer.content : (draft || '').trim()
}

export function followUpContent(followUp, draft) {
  if (followUp.status === 'failed') return followUp.answer_content
  return followUp.answer_content ?? (draft || '').trim()
}

export function canPracticeFollowUp(session) {
  return session?.status === 'in_progress' && !['processing', 'ready'].includes(session.report_status)
}

export function hasProcessingFollowUps(session) {
  return (session?.questions || []).some(question => question.follow_up?.status === 'processing')
}

export function sessionIsBusy(session) {
  return session?.status === 'generating' || session?.report_status === 'processing' ||
    hasProcessingFollowUps(session) || (session?.questions || []).some(question => question.answer?.status === 'processing')
}
