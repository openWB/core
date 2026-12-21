export type PriceBehavior = 'charge' | 'mode' | 'self'

export interface PriceBand {
  /** Highest price (ct/kWh) this band applies up to, null for the open-ended last band. */
  upTo: number | null
  behavior: PriceBehavior
}

/** Price bands in ascending order, following the backend: active charging is checked first and wins over the mode. */
export function priceBands(
  limitActive: boolean,
  limit: number,
  chargeActive: boolean,
  chargeLimit: number,
): PriceBand[] {
  const bands: PriceBand[] = []
  let floor = -Infinity
  if (chargeActive) {
    bands.push({ upTo: chargeLimit, behavior: 'charge' })
    floor = chargeLimit
  }
  if (limitActive && limit > floor) bands.push({ upTo: limit, behavior: 'mode' })
  bands.push({ upTo: null, behavior: 'self' })
  return bands
}
