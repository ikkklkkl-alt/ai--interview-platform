import test from 'node:test'
import assert from 'node:assert/strict'
import { ref } from 'vue'
import { mountComponent } from './helpers/components.js'

const evaluation = {
  rubric_version: 'v2',
  rubric: {
    accuracy: { score: 0, reason: 'Incorrect premise', evidence: ['quoted premise'] },
    depth: { score: 75, reason: 'Explained alternatives', evidence: ['alternative A'] },
    structure: { score: 90, reason: 'Clear sequence', evidence: [] }
  },
  point_assessments: [
    { point: 'Tradeoffs', status: 'met', reason: 'Both options covered', evidence: ['tradeoff evidence'] },
    { point: 'Metrics', status: 'missing', reason: 'No measurements', evidence: [] },
    { point: 'Complexity', status: 'incorrect', reason: 'Wrong complexity', evidence: ['O(1) claim'] }
  ],
  priority_improvement: 'Correct the complexity claim first'
}

test('EvaluationDetails renders rubric scores including zero, reasons, evidence, all point statuses and priority; null renders nothing', async t => {
  const details = await mountComponent('EvaluationDetails', { evaluation })
  const legacy = await mountComponent('EvaluationDetails', { evaluation: null })
  t.after(() => { details.app.unmount(); legacy.app.unmount() })
  const text = details.text()
  for (const value of ['v2', '准确性：0', '深度：75', '结构：90', '已覆盖', '未覆盖', '有误', 'quoted premise', 'tradeoff evidence', 'No measurements', 'Correct the complexity claim first']) {
    assert.ok(text.includes(value), `missing ${value}`)
  }
  assert.equal(legacy.text(), '')
})

const followUp = status => ({ id: 3, content: 'Explain this decision', target: 'Compare alternatives', status, answer_content: null })

test('FollowUpPractice offers optional input, emits draft updates/submit/skip and disables empty submission', async t => {
  const events = []
  const practice = await mountComponent('FollowUpPractice', {
    followUp: followUp('ready'), modelValue: 'draft',
    'onUpdate:modelValue': value => events.push(['draft', value]),
    onSubmit: () => events.push(['submit']), onSkip: () => events.push(['skip'])
  })
  t.after(practice.app.unmount)
  assert.match(practice.text(), /仅用于练习，不计入本题得分或面试综合评分/)
  assert.match(practice.text(), /Explain this decision.*Compare alternatives/s)
  practice.findAll(node => node.type === 'textarea')[0].props.onInput({ target: { value: 'new draft\n' } })
  const buttons = practice.findAll(node => node.type === 'button')
  buttons[1].props.onClick()
  buttons[0].props.onClick()
  assert.deepEqual(events, [['draft', 'new draft\n'], ['submit'], ['skip']])
  const empty = await mountComponent('FollowUpPractice', { followUp: followUp('ready'), modelValue: '  ' })
  t.after(empty.app.unmount)
  assert.equal(empty.findAll(node => node.type === 'button')[1].props.disabled, true)
})

test('FollowUpPractice failed retry shows immutable answer, completed result reuses evaluation, readonly exposes no actions and retains draft', async t => {
  const failed = await mountComponent('FollowUpPractice', {
    followUp: { ...followUp('failed'), answer_content: 'Original answer', feedback: 'Try again' }
  })
  t.after(failed.app.unmount)
  assert.match(failed.text(), /Original answer/)
  assert.match(failed.text(), /回答不可修改/)
  assert.match(failed.text(), /重试追问评分/)
  assert.equal(failed.findAll(node => node.type === 'textarea').length, 0)
  assert.equal(failed.findAll(node => node.type === 'button')[1].props.disabled, false)
  failed.updateProps({ followUp: followUp('failed'), modelValue: 'replacement draft' })
  await failed.nextTick()
  assert.equal(failed.findAll(node => node.type === 'button')[1].props.disabled, true)
  const completed = await mountComponent('FollowUpPractice', {
    followUp: { ...followUp('completed'), answer_content: 'Practice answer', score: 92, feedback: 'Good answer', suggested_answer: 'Reference answer', evaluation }
  })
  t.after(completed.app.unmount)
  assert.match(completed.text(), /练习得分/)
  assert.match(completed.text(), /Good answer.*评分依据.*Correct the complexity claim first.*Reference answer/s)
  assert.equal(completed.findAll(node => node.type === 'button').length, 0)
  for (const status of ['ready', 'failed', 'processing', 'skipped']) {
    const readonly = await mountComponent('FollowUpPractice', { followUp: followUp(status), readonly: true, modelValue: 'preserved draft' })
    t.after(readonly.app.unmount)
    assert.equal(readonly.findAll(node => node.type === 'textarea' || node.type === 'button').length, 0)
    if (status === 'ready') assert.match(readonly.text(), /未提交草稿（已保留）：preserved draft/)
  }
})

test('ResumeProfileEditor edits full profile through real inputs, retains blank lines while typing, and normalizes on save', async t => {
  const original = {
    name: 'Ada', education: [{ school: 'School' }], certificates: ['Cert'],
    skills: ['Vue'], projects: [{ name: 'App', role: 'Dev', description: 'Before', tech_stack: ['Vue'], highlights: ['Launch'], extra: 'preserve' }],
    work_experience: [{ company: 'Co', title: 'Engineer', start_date: '2020', description: 'Before', achievements: ['Launch'] }]
  }
  const draft = ref(original)
  let saved
  // Forward updates as a parent v-model would, exercising the controlled editor.
  const editor = await mountComponent('ResumeProfileEditor', {
    modelValue: draft.value,
    'onUpdate:modelValue': value => { draft.value = value; editor.updateProps({ modelValue: value }) },
    onSave: value => { saved = value }
  })
  t.after(editor.app.unmount)
  assert.match(editor.text(), /需要重新进行岗位匹配；已有面试保留创建时的简历快照/)
  const input = async (index, value) => {
    editor.findAll(node => ['input', 'textarea'].includes(node.type))[index].props.onInput({ target: { value } })
    await editor.nextTick()
  }
  await input(0, ' Vue \n\nJavaScript\n')
  assert.deepEqual([...draft.value.skills], [' Vue ', '', 'JavaScript', ''])
  await input(2, 'Lead')
  await input(3, 'After')
  await input(4, 'Vue\n TypeScript ')
  await input(5, ' Delivered \n')
  await input(6, 'New work description')
  await input(7, ' Improved performance \n')
  editor.findAll(node => node.type === 'form')[0].props.onSubmit({ preventDefault() {} })
  assert.deepEqual(saved, {
    ...original, skills: ['Vue', 'JavaScript'],
    projects: [{ ...original.projects[0], role: 'Lead', description: 'After', tech_stack: ['Vue', 'TypeScript'], highlights: ['Delivered'] }],
    work_experience: [{ ...original.work_experience[0], description: 'New work description', achievements: ['Improved performance'] }]
  })
  assert.equal(original.projects[0].description, 'Before')
  const add = editor.findAll(node => node.type === 'button').find(node => node.children.some(child => child.text === '添加项目'))
  add.props.onClick()
  await editor.nextTick()
  assert.equal(draft.value.projects.length, 2)
  editor.findAll(node => node.type === 'button')[0].props.onClick()
  await editor.nextTick()
  assert.equal(draft.value.projects.length, 1)
  assert.equal(draft.value.projects[0].name, '')
})
