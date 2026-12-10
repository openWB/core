import { describe, expect, it } from 'vitest'
import { channelAvailable, configuredProvider, priceCutoff, SOURCE_CHANNELS } from './priceChannels'

const hardware = { inverter: true, battery: false, bidi: false }

describe('priceCutoff', () => {
  it('ends where the last step of the combined price ends', () => {
    expect(priceCutoff({ '1000': 1, '1900': 1, '2800': 1 }, 99)).toBe(2800 * 1000 + 900 * 1000 - 1)
  })

  it('reaches the end of today with a single step and is null without data', () => {
    expect(priceCutoff({ '1000': 1 }, 99)).toBe(99)
    expect(priceCutoff({}, 99)).toBeNull()
  })
})

describe('source channels', () => {
  it('start hidden and need their hardware', () => {
    expect(SOURCE_CHANNELS.every((channel) => channel.hiddenByDefault)).toBe(true)
    const available = SOURCE_CHANNELS.filter((channel) => channelAvailable(channel, hardware)).map((c) => c.key)
    expect(available).toEqual(['pv_price', 'feed_in_price'])
  })
})

describe('configuredProvider', () => {
  it('treats the unset provider like no provider', () => {
    expect(configuredProvider({ type: null, name: '' })).toBeUndefined()
    expect(configuredProvider(undefined)).toBeUndefined()
    expect(configuredProvider({ type: 'awattar', name: 'Awattar' })?.name).toBe('Awattar')
  })
})
