import type { CategoryKey } from '@/types/chart'

/** Consumption-side categories drawn below the zero line when the user opts in. Grid and counters are already signed (import +, export -); battery power is + while charging. */
const BELOW_ZERO: CategoryKey[] = ['house', 'consumer', 'chargepoint', 'battery']

export type PowerSign = 1 | -1

export function belowZeroSign(category: CategoryKey, enabled: boolean): PowerSign {
  return enabled && BELOW_ZERO.includes(category) ? -1 : 1
}

export function applySign(power: number, sign: PowerSign): number {
  return sign === -1 && power !== 0 ? -power : power
}

/** A flipped value is shown as a plain positive number. */
export function withoutSign(formatted: string): string {
  return formatted.replace(/^[-−]/, '')
}
