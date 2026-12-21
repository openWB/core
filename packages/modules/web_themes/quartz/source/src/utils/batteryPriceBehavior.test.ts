import { describe, expect, it } from 'vitest'
import { priceBands } from './batteryPriceBehavior'

describe('priceBands', () => {
  it('is plain self-regulation when both limits are off', () => {
    expect(priceBands(false, 26.8, false, 16)).toEqual([{ upTo: null, behavior: 'self' }])
  })

  it('applies the mode up to the price limit when only that is on', () => {
    expect(priceBands(true, 26.8, false, 16)).toEqual([
      { upTo: 26.8, behavior: 'mode' },
      { upTo: null, behavior: 'self' },
    ])
  })

  it('charges below the charge limit and falls back to self-regulation above it when only that is on', () => {
    expect(priceBands(false, 26.8, true, 16)).toEqual([
      { upTo: 16, behavior: 'charge' },
      { upTo: null, behavior: 'self' },
    ])
  })

  it('stacks charge, mode and self-regulation when both are on', () => {
    expect(priceBands(true, 26.8, true, 16)).toEqual([
      { upTo: 16, behavior: 'charge' },
      { upTo: 26.8, behavior: 'mode' },
      { upTo: null, behavior: 'self' },
    ])
  })

  it.each([16, 10])('never reaches the mode when the charge limit is not below the price limit (%s)', (limit) => {
    expect(priceBands(true, limit, true, 16)).toEqual([
      { upTo: 16, behavior: 'charge' },
      { upTo: null, behavior: 'self' },
    ])
  })
})
