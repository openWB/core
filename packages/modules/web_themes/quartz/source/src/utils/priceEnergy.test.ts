import { describe, expect, it } from 'vitest'
import { chargeableEnergy, roundUpToStep, stepLimit } from './priceEnergy'

const HOUR = 3_600_000
// four one-hour slots: 10, 12.34, 30 and 12.34 ct/kWh
const series = [
  { x: 0, y: 10 },
  { x: HOUR, y: 12.34 },
  { x: 2 * HOUR, y: 30 },
  { x: 3 * HOUR, y: 12.34 },
]

describe('chargeableEnergy', () => {
  it('adds the length of all slots at or below the limit times the power', () => {
    expect(chargeableEnergy(series, 12.4, 11, 0).kwh).toBeCloseTo(33)
  })

  it('counts a price equal to the limit as allowed', () => {
    expect(chargeableEnergy(series, 10, 11, 0).kwh).toBeCloseTo(11)
  })

  it('only counts the rest of the running slot', () => {
    expect(chargeableEnergy(series, 10, 11, HOUR / 2).kwh).toBeCloseTo(5.5)
  })

  it('ignores slots that are over, and reports where the price data ends', () => {
    const result = chargeableEnergy(series, 12.4, 11, 2 * HOUR)
    expect(result.kwh).toBeCloseTo(11)
    expect(result.until).toBe(4 * HOUR)
  })

  it('is zero without prices', () => {
    expect(chargeableEnergy([], 10, 11, 0)).toEqual({ kwh: 0, until: 0, average: 0, cost: 0, capped: false })
  })

  it('prices the energy by slot and gives the mean price', () => {
    const result = chargeableEnergy(series, 12.4, 10, 0)
    // 10 kWh at 10 ct, 10 kWh at 12.34 ct, 10 kWh at 12.34 ct
    expect(result.cost).toBeCloseTo((10 * 10 + 10 * 12.34 + 10 * 12.34) / 100)
    expect(result.average).toBeCloseTo((10 * 10 + 10 * 12.34 + 10 * 12.34) / 30)
    expect(result.capped).toBe(false)
  })

  it('charges in the first slots under the limit and stops at the cap', () => {
    const result = chargeableEnergy(series, 12.4, 10, 0, 15)
    expect(result.kwh).toBeCloseTo(15)
    expect(result.capped).toBe(true)
    expect(result.until).toBeCloseTo(1.5 * HOUR)
    expect(result.average).toBeCloseTo((10 * 10 + 5 * 12.34) / 15)
  })

  it('does not stop when the cap is above what fits', () => {
    const result = chargeableEnergy(series, 12.4, 10, 0, 100)
    expect(result.kwh).toBeCloseTo(30)
    expect(result.capped).toBe(false)
    expect(result.until).toBe(4 * HOUR)
  })

  it('has nothing to charge once the cap is reached', () => {
    const result = chargeableEnergy(series, 12.4, 10, 0, 0)
    expect(result).toMatchObject({ kwh: 0, average: 0, cost: 0, capped: true })
  })
})

describe('stepLimit', () => {
  it('rounds a slot price up to 0.1 ct so the slot stays included', () => {
    expect(stepLimit(series, 10, 1, 0)).toBe(12.4)
  })

  it('steps to the next lower slot price', () => {
    expect(stepLimit(series, 30, -1, 0)).toBe(12.4)
    expect(stepLimit(series, 12.4, -1, 0)).toBe(10)
  })

  it('jumps over several slots with the same price at once', () => {
    expect(chargeableEnergy(series, stepLimit(series, 10, 1, 0) ?? 0, 1, 0).kwh).toBeCloseTo(3)
  })

  it('starts from a limit that is not on a slot price', () => {
    expect(stepLimit(series, 11, 1, 0)).toBe(12.4)
    expect(stepLimit(series, 11, -1, 0)).toBe(10)
  })

  it('ignores slots that are over', () => {
    expect(stepLimit(series, 5, 1, HOUR)).toBe(12.4)
    expect(stepLimit(series, 12.4, -1, HOUR)).toBeUndefined()
  })

  it('returns undefined at either end', () => {
    expect(stepLimit(series, 30, 1, 0)).toBeUndefined()
    expect(stepLimit(series, 10, -1, 0)).toBeUndefined()
  })
})

describe('roundUpToStep', () => {
  it('rounds up so the slot itself stays below the limit', () => {
    expect(roundUpToStep(12.34)).toBe(12.4)
    expect(roundUpToStep(12.31)).toBe(12.4)
  })

  it('keeps a price that is already on the step', () => {
    expect(roundUpToStep(12.3)).toBe(12.3)
    expect(roundUpToStep(10)).toBe(10)
  })
})

describe('stepLimit within the slider range', () => {
  const wide = [
    { x: 0, y: -5 },
    { x: HOUR, y: 20 },
    { x: 2 * HOUR, y: 55 },
  ]

  it('stops at the upper end of the slider', () => {
    expect(stepLimit(wide, 20, 1, 0)).toBe(50)
    expect(stepLimit(wide, 50, 1, 0)).toBeUndefined()
  })

  it('stops at the lower end of the slider', () => {
    expect(stepLimit(wide, 20, -1, 0)).toBe(0)
    expect(stepLimit(wide, 0, -1, 0)).toBeUndefined()
  })
})

