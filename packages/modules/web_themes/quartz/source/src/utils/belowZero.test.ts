import { describe, expect, it } from 'vitest'
import { applySign, belowZeroSign, withoutSign } from './belowZero'

describe('belowZeroSign', () => {
  it('flips only the consumption side', () => {
    for (const key of ['house', 'consumer', 'chargepoint', 'battery'] as const) {
      expect(belowZeroSign(key, true)).toBe(-1)
    }
    for (const key of ['pv', 'grid', 'counter'] as const) {
      expect(belowZeroSign(key, true)).toBe(1)
    }
  })

  it('changes nothing while the option is off', () => {
    expect(belowZeroSign('house', false)).toBe(1)
  })
})

describe('applySign', () => {
  it('negates positive and negative power', () => {
    expect(applySign(2.5, -1)).toBe(-2.5)
    expect(applySign(-1, -1)).toBe(1)
  })

  it('keeps zero a plain zero', () => {
    expect(Object.is(applySign(0, -1), 0)).toBe(true)
  })

  it('leaves the value alone for sign 1', () => {
    expect(applySign(2.5, 1)).toBe(2.5)
  })
})

describe('withoutSign', () => {
  it('strips a hyphen or typographic minus', () => {
    expect(withoutSign('-1,5')).toBe('1,5')
    expect(withoutSign('−1,5')).toBe('1,5')
  })

  it('keeps an unsigned number', () => {
    expect(withoutSign('0,342')).toBe('0,342')
  })
})
