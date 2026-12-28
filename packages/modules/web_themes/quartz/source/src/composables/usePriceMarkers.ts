import { computed, ref, watchEffect } from 'vue'
import { readStorage, writeStorage } from '@/utils/storage'

function persisted<T>(key: string, fallback: T, parse: (raw: string) => T) {
  const stored = readStorage(key)
  const value = ref<T>(stored === null ? fallback : parse(stored))
  watchEffect(() => writeStorage(key, String(value.value)))
  return value
}

const parseBoolean = (raw: string) => raw === 'true'
const parseNumber = (fallback: number) => (raw: string) => (Number.isFinite(Number(raw)) ? Number(raw) : fallback)

// shared by the settings and the charts, so created once
const lowerEnabled = persisted('quartz-price-marker-lower-on', false, parseBoolean)
const lower = persisted('quartz-price-marker-lower', 25, parseNumber(25))
const upperEnabled = persisted('quartz-price-marker-upper-on', false, parseBoolean)
const upper = persisted('quartz-price-marker-upper', 35, parseNumber(35))

/** Two optional reference lines (ct/kWh) in the price charts, e.g. "cheap" and "expensive". Display only. */
export function usePriceMarkers() {
  const markers = computed(() => ({
    lower: lowerEnabled.value ? lower.value : undefined,
    upper: upperEnabled.value ? upper.value : undefined,
  }))
  return { lowerEnabled, lower, upperEnabled, upper, markers }
}
