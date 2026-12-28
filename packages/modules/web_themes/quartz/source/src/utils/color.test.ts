import { describe, expect, it } from 'vitest'
import { hexToRgba, shadeColor } from './color'

describe('hexToRgba', () => {
  it('converts a six digit color', () => {
    expect(hexToRgba('#1f9d55', 0.5)).toBe('rgba(31, 157, 85, 0.5)')
  })

  it('converts a shortened three digit color', () => {
    expect(hexToRgba('#fff', 0.85)).toBe('rgba(255, 255, 255, 0.85)')
    expect(hexToRgba('#0af')).toBe('rgba(0, 170, 255, 1)')
  })
})

describe('shadeColor', () => {
  it('handles a shortened color like its long form', () => {
    expect(shadeColor('#fff', -20)).toBe(shadeColor('#ffffff', -20))
  })
})
