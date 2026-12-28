import type { PricePoint } from './priceRuns'

const HOUR_MS = 3_600_000
/** Range of the eco price slider in ct/kWh; limits set by the step buttons stay inside it. */
export const ECO_PRICE_MIN = 0
export const ECO_PRICE_MAX = 50
const EPSILON = 1e-6

function slotLength(series: PricePoint[]): number {
  return series.length > 1 ? series[series.length - 1].x - series[series.length - 2].x : HOUR_MS
}

/** Slot prices rounded up to the slider's 0.1 ct step, so a limit taken from a slot still includes that slot. */
export function roundUpToStep(price: number): number {
  return Math.ceil(price * 10 - EPSILON) / 10
}

export interface ChargeEstimate {
  kwh: number
  /** When the price data ends, or when `maxKwh` is reached. */
  until: number
  /** Mean price of the energy in ct/kWh. */
  average: number
  /** Cost of the energy in EUR. */
  cost: number
  capped: boolean
}

/**
 * Energy in kWh that fits into the slots at or below the limit from `from` on, with its price. The vehicle charges in the
 * first slots under the limit, so a cap (`maxKwh`, e.g. the amount limit) ends the estimate early. The last slot is as long as the one before it.
 */
export function chargeableEnergy(
  series: PricePoint[],
  limit: number,
  powerKw: number,
  from: number,
  maxKwh?: number,
): ChargeEstimate {
  const length = slotLength(series)
  let kwh = 0
  let costCt = 0
  let until = series.length ? series[series.length - 1].x + length : from
  let capped = false
  for (let i = 0; i < series.length; i++) {
    const slot = series[i]
    const end = i + 1 < series.length ? series[i + 1].x : slot.x + length
    if (slot.y > limit + EPSILON || end <= from) continue
    const start = Math.max(slot.x, from)
    const slotKwh = ((end - start) / HOUR_MS) * powerKw
    const take = Math.max(0, Math.min(slotKwh, maxKwh === undefined ? Infinity : maxKwh - kwh))
    kwh += take
    costCt += take * slot.y
    if (maxKwh !== undefined && kwh >= maxKwh - EPSILON) {
      capped = true
      until = powerKw > 0 ? start + (take / powerKw) * HOUR_MS : start
      break
    }
  }
  return { kwh, until, average: kwh > 0 ? costCt / kwh : 0, cost: costCt / 100, capped }
}

/** The next limit above or below `limit` that takes in or drops at least one more slot from `from` on, or undefined at the end of the list. */
export function stepLimit(series: PricePoint[], limit: number, direction: 1 | -1, from: number): number | undefined {
  const length = slotLength(series)
  const limits = series
    .filter((slot, i) => (i + 1 < series.length ? series[i + 1].x : slot.x + length) > from)
    .map((slot) => roundUpToStep(slot.y))
  const candidates = limits.filter((value) => (direction === 1 ? value > limit + EPSILON : value < limit - EPSILON))
  if (candidates.length === 0) return undefined
  const next = direction === 1 ? Math.min(...candidates) : Math.max(...candidates)
  const clamped = Math.min(ECO_PRICE_MAX, Math.max(ECO_PRICE_MIN, next))
  // a slot beyond the slider's range cannot be set: then there is no further step
  return Math.abs(clamped - limit) < EPSILON ? undefined : clamped
}
