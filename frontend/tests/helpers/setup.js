import { readFile } from 'node:fs/promises'
import { parse } from '@vue/compiler-sfc'
import { ref, reactive, computed, watch, effectScope } from 'vue'
import * as workflows from '../../src/utils/workflows.js'
import * as resumeProfile from '../../src/utils/resumeProfile.js'

// Execute actual setup code, replacing only API/router/lifecycle boundaries.
export async function setup(name, api, exposed, extra = {}) {
  const source = await readFile(new URL(`../../src/views/${name}.vue`, import.meta.url), 'utf8')
  const { descriptor } = parse(source)
  const script = descriptor.scriptSetup.content.replace(/^import[\s\S]*?from ['"][^'"]+['"]\s*$/gm, '')
  const messages = []
  const dependencies = {
    ref, reactive, computed, watch, ...workflows, ...resumeProfile, api,
    onMounted: () => {},
    useRoute: () => ({ params: { sessionId: 7, resumeId: 3 }, query: {} }),
    useRouter: () => ({ push: () => {} }),
    usePolling: () => ({ run: fn => fn(), start: () => {}, stop: () => {} }),
    useAuthStore: () => ({ user: { id: 1 } }),
    getErrorMessage: e => e.message,
    ElMessage: Object.fromEntries(['success', 'warning', 'error', 'info'].map(key => [key, text => messages.push(text)])),
    ...extra
  }
  const scope = effectScope()
  const state = scope.run(() => new Function(...Object.keys(dependencies), `${script}\nreturn { ${exposed.join(', ')} }`)(...Object.values(dependencies)))
  return { ...state, messages, dispose: () => scope.stop(), source }
}
