import { computed } from 'vue'
import { useMqttStore } from '@/stores/mqtt-store'

const DEFAULT_DC_MAX_POWER_KW = 300

/** Charge type and vehicle capabilities of one chargepoint; both charge types are false while the config topics load. */
export function useChargePointCaps(chargePointId: () => number) {
  const mqttStore = useMqttStore()
  const acChargingEnabled = computed(() => mqttStore.chargePointChargeType(chargePointId()) === 'AC')
  const dcChargingEnabled = computed(() => mqttStore.chargePointChargeType(chargePointId()) === 'DC')
  const dcMaxPower = computed(() => mqttStore.chargePointDcMaxPower(chargePointId()) ?? DEFAULT_DC_MAX_POWER_KW)
  const socAvailable = computed(() => mqttStore.chargePointConnectedVehicleSocType(chargePointId()) !== undefined)
  return { acChargingEnabled, dcChargingEnabled, dcMaxPower, socAvailable }
}
