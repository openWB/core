import { computed } from 'vue'
import { useMqttStore } from '@/stores/mqtt-store'

export const BATTERY_OVERVIEW_ID = -1

export function useBatteries() {
  const mqttStore = useMqttStore()

  // with more than one battery, the overview card is added
  const batteryIds = computed(() => {
    const ids = mqttStore.batteryIds
    return ids.length > 1 ? [BATTERY_OVERVIEW_ID, ...ids] : ids
  })

  return { batteryIds }
}
