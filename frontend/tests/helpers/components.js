import { readFile } from 'node:fs/promises'
import { parse, compileScript } from '@vue/compiler-sfc'
import { createRenderer, defineComponent, h, nextTick, shallowReactive } from 'vue'

const cache = new Map()
export async function componentURL(url) {
  if (cache.has(url.href)) return cache.get(url.href)
  const { descriptor } = parse(await readFile(url, 'utf8'))
  let code = compileScript(descriptor, { id: url.pathname, inlineTemplate: true }).content
  for (const match of [...code.matchAll(/from ['"]([^'"]+)['"]/g)]) {
    const specifier = match[1]
    let resolved
    if (specifier === 'vue') resolved = import.meta.resolve('vue')
    else {
      const target = specifier.startsWith('@/')
        ? new URL(`../../src/${specifier.slice(2)}`, import.meta.url)
        : new URL(specifier, url)
      if (specifier.endsWith('.vue')) resolved = await componentURL(target)
      else { if (!target.pathname.endsWith('.js')) target.pathname += '.js'; resolved = target.href }
    }
    code = code.replace(match[0], `from ${JSON.stringify(resolved)}`)
  }
  const result = `data:text/javascript;base64,${Buffer.from(code).toString('base64')}`
  cache.set(url.href, result)
  return result
}

// A small Vue host renderer exercises real templates and event handlers without a browser dependency.
export async function mountComponent(name, props = {}) {
  const { default: component } = await import(await componentURL(new URL(`../../src/components/${name}.vue`, import.meta.url)))
  const node = (type, text = '') => ({ type, text, props: {}, children: [], parent: null })
  const remove = child => {
    if (child.parent) child.parent.children.splice(child.parent.children.indexOf(child), 1)
    child.parent = null
  }
  const renderer = createRenderer({
    createElement: type => node(type), createText: text => node('#text', text), createComment: text => node('#comment', text),
    setText: (item, text) => { item.text = text },
    setElementText: (item, text) => { item.text = text; item.children = [] },
    patchProp: (item, key, _, value) => { item.props[key] = value },
    insert: (child, parent, anchor = null) => {
      remove(child)
      const index = anchor ? parent.children.indexOf(anchor) : -1
      parent.children.splice(index < 0 ? parent.children.length : index, 0, child)
      child.parent = parent
    },
    remove, parentNode: item => item.parent,
    nextSibling: item => item.parent?.children[item.parent.children.indexOf(item) + 1] || null
  })
  const state = shallowReactive({ ...props })
  const app = renderer.createApp({ setup: () => () => h(component, state) })
  const wrapper = tag => defineComponent({ setup: (_, { slots }) => () => h(tag, null, slots.default?.()) })
  app.component('ElTag', wrapper('span'))
  app.component('ElFormItem', defineComponent({ props: ['label'], setup: (p, { slots }) => () => h('label', null, [p.label, slots.default?.()]) }))
  app.component('ElForm', wrapper('form'))
  app.component('ElButton', wrapper('button'))
  app.component('ElAlert', defineComponent({ props: ['title'], setup: p => () => h('aside', p.title) }))
  app.component('ElInput', defineComponent({
    props: ['modelValue', 'type'], emits: ['update:modelValue'],
    setup: (p, { emit }) => () => h(p.type === 'textarea' ? 'textarea' : 'input', {
      value: p.modelValue, onInput: event => emit('update:modelValue', event.target.value)
    })
  }))
  const root = node('root')
  app.mount(root)
  const text = item => (item.type === '#comment' ? '' : item.text) + item.children.map(text).join('')
  const findAll = predicate => {
    const found = []
    const visit = item => { if (predicate(item)) found.push(item); item.children.forEach(visit) }
    visit(root)
    return found
  }
  return { app, root, text: () => text(root), findAll, nextTick, updateProps: values => Object.assign(state, values) }
}
