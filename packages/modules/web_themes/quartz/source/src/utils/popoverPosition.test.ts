import { describe, expect, it } from 'vitest'
import { popoverPosition } from './popoverPosition'

const viewport = { width: 1000, height: 800 }
const panel = { width: 220, height: 200 }
const trigger = (top: number, right: number) => ({
  top,
  bottom: top + 26,
  left: right - 26,
  right,
  width: 26,
  height: 26,
})

describe('popoverPosition', () => {
  it('opens below, right-aligned, when there is room', () => {
    expect(popoverPosition(trigger(100, 500), panel, viewport)).toEqual({ above: false, left: 500 - 220 - (500 - 26) })
  })

  it('flips above when it does not fit below', () => {
    expect(popoverPosition(trigger(700, 500), panel, viewport).above).toBe(true)
  })

  it('stays below when it fits neither side but there is more room below', () => {
    expect(popoverPosition(trigger(60, 500), panel, { width: 1000, height: 250 }).above).toBe(false)
  })

  it('is shifted right to stay inside the left edge of the viewport', () => {
    const pos = popoverPosition(trigger(100, 60), panel, viewport)
    expect(pos.left + 34).toBe(8)
  })

  it('is shifted left to stay inside the right edge of the viewport', () => {
    const pos = popoverPosition(trigger(100, 1200), panel, viewport)
    expect(pos.left + (1200 - 26)).toBe(1000 - 220 - 8)
  })
})
