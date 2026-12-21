export type PriceChannelKey = 'flexible_tariff' | 'grid_fee' | 'pv_price' | 'bat_price' | 'feed_in_price' | 'cp_price'
export type PriceHardware = 'inverter' | 'battery' | 'bidi'

export interface PriceChannel {
  key: PriceChannelKey
  label: string
  /** Fixed colors, the same ones the settings UI uses for the price chart. */
  color?: string
  /** The sources of the energy mix start hidden and are switched on in the legend. */
  hiddenByDefault?: boolean
  requires?: PriceHardware
}

export const SOURCE_CHANNELS: PriceChannel[] = [
  { key: 'pv_price', label: 'Preis für Erzeugung', color: 'rgba(255, 140, 0, 0.9)', hiddenByDefault: true, requires: 'inverter' },
  { key: 'bat_price', label: 'Preis für Speicherentladung', color: 'rgba(0, 90, 200, 0.9)', hiddenByDefault: true, requires: 'battery' },
  { key: 'feed_in_price', label: 'Einspeisevergütung', color: 'rgba(120, 60, 180, 0.9)', hiddenByDefault: true, requires: 'inverter' },
  { key: 'cp_price', label: 'Rückspeisung aus Ladepunkten', color: 'rgba(0, 150, 110, 0.9)', hiddenByDefault: true, requires: 'bidi' },
]

/** The single prices must not reach further than the combined price: its last step ends where they may end. Null without a combined price. */
export function priceCutoff(total: Record<string, number>, endOfToday: number): number | null {
  const times = Object.keys(total)
    .map((timestamp) => Number(timestamp) * 1000)
    .filter(Number.isFinite)
    .sort((a, b) => a - b)
  if (times.length === 0) return null
  const last = times[times.length - 1]
  if (times.length === 1) return endOfToday
  return last + (last - times[times.length - 2]) - 1
}

export function channelAvailable(channel: PriceChannel, hardware: Record<PriceHardware, boolean>): boolean {
  return channel.requires === undefined || hardware[channel.requires]
}

/** An unset provider is published as {type: null}, which is still an object. */
export function configuredProvider<T extends { type?: string | null }>(provider: T | undefined): T | undefined {
  return provider?.type ? provider : undefined
}
