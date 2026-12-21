import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { ref } from 'vue'

vi.mock('mqtt', () => ({
  default: {
    connect: () => ({
      connected: true,
      on: vi.fn(),
      subscribe: vi.fn(),
      unsubscribe: vi.fn(),
      end: vi.fn(),
      reconnect: vi.fn(),
      publishAsync: vi.fn().mockResolvedValue(undefined),
    }),
  },
}))

import { useMqttStore } from '@/stores/mqtt-store'
import { useLiveView } from './useLiveView'

function setup(entry: Record<string, number>) {
  const store = useMqttStore()
  store.initialize()
  store.topics['openWB/counter/get/hierarchy'] = [
    {
      id: 0,
      type: 'counter',
      children: [
        { id: 7, type: 'consumer', children: [] },
        { id: 15, type: 'counter', children: [] },
      ],
    },
  ]
  const timestamp = Math.floor(Date.now() / 1000)
  store.topics['openWB/graph/alllivevaluesJson1'] = JSON.stringify({ timestamp, ...entry })
  return useLiveView(ref(10)).categories.value
}

beforeEach(() => {
  vi.stubGlobal('location', { protocol: 'http:', hostname: 'openwb', port: '', reload: vi.fn() })
  vi.stubGlobal('document', { cookie: '', visibilityState: 'visible', addEventListener: vi.fn() })
  setActivePinia(createPinia())
})

describe('counters in the live view', () => {
  // the live feed carries a consumer's own meter as counter12; it is not in the hierarchy and its power is the consumer's
  it('does not subtract an extra meter from the house a second time', () => {
    const categories = setup({ 'house-power': 1, grid: 0, 'counter15-power': 0.3, 'counter12-power': 0.5 })
    const rest = categories.house.individual.find((series) => series.id === 'rest')
    expect(rest?.points.map((p) => p.power)).toEqual([0.7])
    expect(categories.house.individual.map((series) => series.id)).toEqual(['rest', 'counter15'])
    expect(categories.counter.individual).toEqual([])
  })
})
