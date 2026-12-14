import { ref, watchEffect, type Ref } from 'vue'
import { readStorage, writeStorage } from '@/utils/storage'

export function usePersistedBoolean(key: string, defaultValue: boolean): Ref<boolean> {
  const stored = readStorage(key)
  const value = ref(stored === null ? defaultValue : stored === 'true')
  watchEffect(() => writeStorage(key, String(value.value)))
  return value
}
