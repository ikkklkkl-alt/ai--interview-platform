import test from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { parse, compileScript } from '@vue/compiler-sfc'
import { createSSRApp } from 'vue'
import { renderToString } from '@vue/server-renderer'

test('DimensionBars renders null as 未评估 and retains numeric zero', async () => {
  const source = await readFile(new URL('../src/components/DimensionBars.vue', import.meta.url), 'utf8')
  const { descriptor } = parse(source)
  const compiled = compileScript(descriptor, { id: 'dimensions-test', inlineTemplate: true }).content
    .replaceAll('"vue"', JSON.stringify(import.meta.resolve('vue')))
    .replaceAll("'vue'", JSON.stringify(import.meta.resolve('vue')))
    .replace("'@/utils/format'", JSON.stringify(new URL('../src/utils/format.js', import.meta.url).href))
  const { default: component } = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}`)
  const html = await renderToString(createSSRApp(component, { dimensions: { 未考察: null, 零分: 0, 已评分: 81 } }))
  assert.equal((html.match(/未评估/g) || []).length, 1)
  assert.match(html, /class="dim-score">0</)
  assert.match(html, /width:81%/)
  assert.doesNotMatch(html, /null%/)
})
