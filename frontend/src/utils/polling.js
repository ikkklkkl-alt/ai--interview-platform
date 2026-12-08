/** Serialized requests; disposal is permanent, even for late async callbacks. */
export function createPolling(interval = 2500, clock = globalThis) {
  let timer = null
  let task = null
  let pending = null
  let enabled = false
  let disposed = false
  const clear = () => {
    if (timer !== null) clock.clearTimeout(timer)
    timer = null
  }
  const stop = () => { enabled = false; clear() }
  const schedule = () => {
    if (disposed || !enabled || pending || timer !== null) return
    timer = clock.setTimeout(() => {
      timer = null
      run(task).catch(() => stop())
    }, interval)
  }
  const run = (fn, { fresh = false } = {}) => {
    if (disposed) return Promise.resolve()
    if (pending) {
      if (!fresh) return pending
      // A post-mutation refresh must read again after the older request settles.
      const readAgain = () => run(fn)
      return pending.then(readAgain, readAgain)
    }
    clear()
    pending = Promise.resolve().then(() => disposed ? undefined : fn()).finally(() => {
      pending = null
      schedule()
    })
    return pending
  }
  const start = (fn) => {
    if (disposed) return
    task = fn
    enabled = true
    schedule()
  }
  const dispose = () => { disposed = true; stop() }
  return { start, stop, run, dispose }
}
