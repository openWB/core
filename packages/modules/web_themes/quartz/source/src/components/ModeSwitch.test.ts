// @vitest-environment happy-dom
import { describe, expect, it } from 'vitest'
import { createApp, h } from 'vue'
import ModeSwitch from './ModeSwitch.vue'

const options = [
  { value: 'a', label: 'A' },
  { value: 'b', label: 'B' },
]

function mountSwitch(onUpdate: (value: string | number) => void): HTMLButtonElement[] {
  const root = document.createElement('div')
  createApp({ render: () => h(ModeSwitch, { modelValue: 'a', options, onUpdate }) }).mount(root)
  return Array.from(root.querySelectorAll('button'))
}

describe('ModeSwitch', () => {
  it('marks the selected option', () => {
    const buttons = mountSwitch(() => {})

    expect(buttons.map((b) => b.getAttribute('aria-pressed'))).toEqual(['true', 'false'])
  })

  it('emits only when another option is clicked', () => {
    const updates: (string | number)[] = []
    const [selected, other] = mountSwitch((value) => updates.push(value))

    selected!.click()
    expect(updates).toEqual([])

    other!.click()
    expect(updates).toEqual(['b'])
  })
})
