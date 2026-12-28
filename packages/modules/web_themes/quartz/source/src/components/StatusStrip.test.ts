// @vitest-environment happy-dom
import { afterEach, describe, expect, it } from 'vitest'
import { createApp, h, type App } from 'vue'
import { createPinia } from 'pinia'
import { useMqttStore } from '@/stores/mqtt-store'
import StatusStrip from './StatusStrip.vue'

let app: App | undefined

function render(topics: Record<string, unknown>): HTMLElement {
  const root = document.createElement('div')
  const pinia = createPinia()
  app = createApp({ render: () => h(StatusStrip) })
  app.use(pinia)
  Object.assign(useMqttStore(pinia).topics, topics)
  app.mount(root)
  return root
}

afterEach(() => app?.unmount())

describe('StatusStrip', () => {
  it('keeps the price chip when the provider delivers no price, so its fault stays visible', () => {
    const root = render({ 'openWB/optional/ep/configured': true })

    expect(root.textContent).toContain('Strompreis')
    expect(root.textContent).toContain('–')
  })

  it('keeps the forecast chip when the provider delivers no value', () => {
    const root = render({ 'openWB/optional/forecast/configured': true })

    expect(root.textContent).toContain('Prognose')
  })

  it('shows neither chip when nothing is configured', () => {
    const root = render({})

    expect(root.textContent).not.toContain('Strompreis')
    expect(root.textContent).not.toContain('Prognose')
  })
})
