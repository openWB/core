import { beforeEach, describe, expect, it, vi } from 'vitest'

const storage = new Map<string, string>()

beforeEach(() => {
  storage.clear()
  vi.resetModules()
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => storage.get(key) ?? null,
    setItem: (key: string, value: string) => void storage.set(key, value),
  })
})

async function load() {
  const { usePriceMarkers } = await import('./usePriceMarkers')
  return usePriceMarkers()
}

describe('usePriceMarkers', () => {
  it('shows no marker until it is switched on', async () => {
    const { markers } = await load()

    expect(markers.value).toEqual({ lower: undefined, upper: undefined })
  })

  it('offers 25 and 35 ct/kWh as the starting values', async () => {
    const { lower, upper, lowerEnabled, upperEnabled, markers } = await load()
    lowerEnabled.value = true
    upperEnabled.value = true

    expect([lower.value, upper.value]).toEqual([25, 35])
    expect(markers.value).toEqual({ lower: 25, upper: 35 })
  })

  it('remembers the settings', async () => {
    const first = await load()
    first.upperEnabled.value = true
    first.upper.value = 42.5
    await Promise.resolve()

    vi.resetModules()
    const second = await load()
    expect(second.markers.value).toEqual({ lower: undefined, upper: 42.5 })
  })

  it('falls back to the default for a stored value that is not a number', async () => {
    storage.set('quartz-price-marker-lower', 'abc')
    const { lower } = await load()

    expect(lower.value).toBe(25)
  })
})
