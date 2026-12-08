import test from 'node:test'
import assert from 'node:assert/strict'
import { createPolling } from '../src/utils/polling.js'

function fakeClock() {
  const timers = new Map()
  let id = 0
  return {
    timers,
    setTimeout(fn) { timers.set(++id, fn); return id },
    clearTimeout(id) { timers.delete(id) },
    fire() { const [key, fn] = timers.entries().next().value; timers.delete(key); fn() }
  }
}
const flush = () => new Promise(resolve => setImmediate(resolve))
test('slow requests and repeated start/run calls never overlap', async () => {
  const clock = fakeClock()
  const poll = createPolling(10, clock)
  let release
  let calls = 0
  const task = () => { calls++; return new Promise(resolve => { release = resolve }) }
  poll.start(task)
  clock.fire()
  await flush()
  poll.start(task)
  const pending = poll.run(task)
  assert.equal(clock.timers.size, 0)
  assert.equal(calls, 1)
  release()
  await pending
  assert.equal(clock.timers.size, 1)
  clock.fire()
  await flush()
  assert.equal(calls, 2)
  poll.stop()
  release()
  await flush()
  assert.equal(clock.timers.size, 0)
})
test('unmount permanently prevents restart from late callbacks and explicit refresh', async () => {
  const clock = fakeClock()
  const poll = createPolling(10, clock)
  let release
  let calls = 0
  const task = async () => { calls++; await new Promise(resolve => { release = resolve }); poll.start(task) }
  const pending = poll.run(task)
  await flush()
  poll.dispose()
  release()
  await pending
  poll.start(task)
  await poll.run(task)
  assert.equal(calls, 1)
  assert.equal(clock.timers.size, 0)
})
test('task can start itself while running and terminal stop cancels scheduling', async () => {
  const clock = fakeClock()
  const poll = createPolling(10, clock)
  const task = () => poll.start(task)
  await poll.run(task)
  assert.equal(clock.timers.size, 1)
  await poll.run(() => poll.stop())
  assert.equal(clock.timers.size, 0)
})
test('timer request rejection stops without unhandled rejection', async () => {
  const clock = fakeClock()
  const poll = createPolling(10, clock)
  poll.start(async () => { throw new Error('offline') })
  clock.fire()
  await flush()
  assert.equal(clock.timers.size, 0)
})
