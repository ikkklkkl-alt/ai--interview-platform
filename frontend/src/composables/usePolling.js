import { onBeforeUnmount } from 'vue'
import { createPolling } from '../utils/polling.js'

export function usePolling(interval = 2500) {
  const polling = createPolling(interval)
  onBeforeUnmount(polling.dispose)
  return polling
}
