// @vitest-environment happy-dom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, h, type App } from 'vue'
import { createPinia } from 'pinia'
import { useMqttStore } from '@/stores/mqtt-store'
import { formatFixed } from '@/utils/format'
import EcoPriceHint from './EcoPriceHint.vue'

const NOW = Date.UTC(2026, 11, 28, 10, 0, 0)
// ct/kWh per hour from 10:00: 20, 10, 30
const PRICES = { [NOW / 1000]: 0.0002, [NOW / 1000 + 3600]: 0.0001, [NOW / 1000 + 7200]: 0.0003 }

let app: App | undefined

function render(props: Record<string, unknown>, prices: Record<number, number> = PRICES): HTMLElement {
  const root = document.createElement('div')
  const pinia = createPinia()
  app = createApp({ render: () => h(EcoPriceHint, props as never) })
  app.use(pinia)
  useMqttStore(pinia).topics['openWB/optional/ep/get/prices'] = prices
  app.mount(root)
  return root
}

beforeEach(() => {
  vi.useFakeTimers()
  vi.setSystemTime(NOW)
})

afterEach(() => {
  app?.unmount()
  vi.useRealTimers()
})

describe('EcoPriceHint', () => {
  it('estimates the energy of the slots under the limit', () => {
    const root = render({ modelValue: 20, powerKw: 11 })

    expect(root.textContent).toContain('≈ 22 kWh')
    expect(root.textContent).toContain(`Ø ${formatFixed(15, 1)} ct/kWh`)
  })

  it('shows the SoC the energy adds', () => {
    const root = render({ modelValue: 20, powerKw: 11, socPercentPerKwh: 2, soc: 20 })

    expect(root.textContent).toContain('(+44 % SoC)')
  })

  it('does not promise more SoC than the vehicle has room for', () => {
    const root = render({ modelValue: 20, powerKw: 11, socPercentPerKwh: 2, soc: 80 })

    expect(root.textContent).toContain('(+20 % SoC)')
  })

  it('stops at the limit and names it', () => {
    const root = render({ modelValue: 20, powerKw: 11, maxKwh: 5, capLabel: 'SoC-Limit' })

    expect(root.textContent).toContain('≈ 5 kWh')
    expect(root.textContent).toContain('(SoC-Limit)')
  })

  it('reports a limit that is already reached', () => {
    const root = render({ modelValue: 20, powerKw: 11, maxKwh: 0, capLabel: 'Mengenlimit' })

    expect(root.textContent).toContain('Mengenlimit erreicht')
  })

  it('says so when no slot is cheap enough', () => {
    const root = render({ modelValue: 5, powerKw: 11 })

    expect(root.textContent).toContain('Keine günstigen Zeitfenster')
  })

  it('moves the limit to the next cheaper or dearer slot', () => {
    const emitted: number[] = []
    const root = render({ modelValue: 20, powerKw: 11, 'onUpdate:modelValue': (v: number) => emitted.push(v) })
    const [lower, higher] = Array.from(root.querySelectorAll('button'))

    lower.click()
    higher.click()
    expect(emitted).toEqual([10, 30])
  })

  it('disables a step when no further slot exists', () => {
    const root = render({ modelValue: 10, powerKw: 11 })
    const [lower] = Array.from(root.querySelectorAll('button'))

    expect(lower.disabled).toBe(true)
  })

  it('renders nothing without prices', () => {
    const root = render({ modelValue: 20, powerKw: 11 }, {})

    expect(root.textContent?.trim()).toBe('')
  })
})
