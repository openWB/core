// @vitest-environment happy-dom
import { describe, expect, it } from 'vitest'
import { createApp, h } from 'vue'
import StatusBox from './StatusBox.vue'

function render(props: { faultState: number; faultMessage?: string; stateMessage?: string }): HTMLElement {
  const root = document.createElement('div')
  createApp({ render: () => h(StatusBox, props) }).mount(root)
  return root.firstElementChild as HTMLElement
}

describe('StatusBox', () => {
  it('shows the state message as info', () => {
    const box = render({ faultState: 0, stateMessage: 'Lädt' })

    expect(box.textContent?.trim()).toBe('Lädt')
    expect(box.classList.contains('status-box-info')).toBe(true)
  })

  it('shows the fault message instead of the state message', () => {
    const box = render({ faultState: 2, faultMessage: 'Fehler', stateMessage: 'Lädt' })

    expect(box.textContent?.trim()).toBe('Fehler')
    expect(box.classList.contains('status-box-fault')).toBe(true)
  })

  it('ignores a fault without a message and falls back to a default text', () => {
    const box = render({ faultState: 2 })

    expect(box.textContent?.trim()).toBe('Kein Status verfügbar.')
    expect(box.classList.contains('status-box-info')).toBe(true)
  })
})
