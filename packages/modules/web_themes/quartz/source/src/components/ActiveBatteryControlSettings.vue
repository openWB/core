<template>
  <!-- activation/controllability are both decided outside Quartz - only shown once both are true -->
  <div
    v-if="activated && controllableIds.length > 0"
    class="settings-box"
  >
    <div class="settings-group-label mb-2">
      Speichersteuerung
    </div>

    <FieldSlider
      label="Untere Entladeschranke"
      unit="%"
      :min="5"
      :max="100"
      :model-value="minSoc"
      @update="(v) => mqttStore.setBatteryControlSocRange(v, maxSoc)"
    />
    <FieldSlider
      label="Obere Ladeschranke"
      unit="%"
      :min="5"
      :max="100"
      :model-value="maxSoc"
      @update="(v) => mqttStore.setBatteryControlSocRange(minSoc, v)"
    />

    <p
      v-if="!conditionOptions.some((option) => option.value === condition)"
      class="mode-note"
    >
      Die eingestellte Regelbedingung wird hier nicht angeboten und nur in den Einstellungen geändert.
    </p>
    <BaseSegmentedControl
      label="Regelbedingung"
      :model-value="condition"
      :options="conditionOptions"
      @update="mqttStore.setBatteryPowerLimitCondition($event)"
    />

    <template v-if="condition === 'manual' || condition === 'vehicle_charging'">
      <BaseSegmentedControl
        label="Speichersteuerung"
        :model-value="manualMode"
        :options="manualModeOptions"
        @update="mqttStore.setBatteryManualMode($event)"
      />
      <BaseSegmentedControl
        v-if="manualMode === 'manual_limit'"
        label="Regelmodus"
        :model-value="powerLimitMode"
        :options="powerLimitModeOptions"
        @update="mqttStore.setBatteryPowerLimitMode($event)"
      />
    </template>

    <template v-if="condition === 'price_limit'">
      <div
        v-if="!mqttStore.electricityPriceControllable"
        class="status-box status-box-warning my-2.5"
      >
        Preisbasierte Steuerung braucht einen dynamischen oder zeitabhängigen Strompreis-Tarif. Bitte in den übergreifenden Ladeeinstellungen konfigurieren.
      </div>
      <template v-else>
        <ToggleRow
          label="Preisgrenze für Netzbezug statt Speicherentladung"
          :model-value="priceLimitActivated"
          @update:model-value="mqttStore.setBatteryPriceLimitActivated($event)"
        />
        <FieldSlider
          label="Eigenregelung für Strompreise über"
          unit="ct/kWh"
          :min="0"
          :max="50"
          :step="0.1"
          :decimals="1"
          :model-value="priceLimit"
          @update="mqttStore.setBatteryPriceLimit"
        />
        <BaseSegmentedControl
          label="Regelmodus für Strompreise zwischen Preisgrenzen"
          :model-value="powerLimitMode"
          :options="powerLimitModeOptions"
          @update="mqttStore.setBatteryPowerLimitMode($event)"
        />
        <ToggleRow
          label="Preisgrenze für Regelmodus (aktiv laden)"
          :model-value="priceChargeActivated"
          @update:model-value="mqttStore.setBatteryPriceChargeActivated($event)"
        />
        <FieldSlider
          label="Speicher aktiv laden für Strompreise unter"
          unit="ct/kWh"
          :min="0"
          :max="50"
          :step="0.1"
          :decimals="1"
          :model-value="chargeLimit"
          @update="mqttStore.setBatteryChargeLimit"
        />
      </template>
    </template>

    <ModuleMessage
      v-if="activeBehavior.length"
      class="mt-3"
      title="Aktuell aktiv"
      :fault-state="0"
      :messages="activeBehavior"
    />
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useMqttStore } from '@/stores/mqtt-store'
import { formatMaxDecimals } from '@/utils/format'
import BaseSegmentedControl from './BaseSegmentedControl.vue'
import FieldSlider from './FieldSlider.vue'
import ModuleMessage from './ModuleMessage.vue'
import ToggleRow from './ToggleRow.vue'

const mqttStore = useMqttStore()

const activated = computed(() => mqttStore.batteryControlActivated())
const minSoc = computed(() => mqttStore.batteryControlMinSoc())
const maxSoc = computed(() => mqttStore.batteryControlMaxSoc())
const condition = computed(() => mqttStore.batteryPowerLimitCondition())
const manualMode = computed(() => mqttStore.batteryManualMode())
const powerLimitMode = computed(() => mqttStore.batteryPowerLimitMode())
const priceLimitActivated = computed(() => mqttStore.batteryPriceLimitActivated())
const priceLimit = computed(() => mqttStore.batteryPriceLimit())
const priceChargeActivated = computed(() => mqttStore.batteryPriceChargeActivated())
const chargeLimit = computed(() => mqttStore.batteryChargeLimit())

const controllableIds = computed(() =>
  mqttStore.batteryIds.filter((id) => mqttStore.batteryInstancePowerLimitControllable(id) === true),
)

const allConditionOptions = [
  { value: 'manual', label: 'Manuell' },
  { value: 'vehicle_charging', label: 'Fahrzeugladung aktiv' },
  { value: 'price_limit', label: 'Preisgrenze' },
] as const
// without a tariff provider the price limit cannot work, but stays visible while it is the active condition
const conditionOptions = computed(() =>
  allConditionOptions.filter(
    (option) => option.value !== 'price_limit' || mqttStore.electricityPriceControllable || condition.value === 'price_limit',
  ),
)

const manualModeOptions = computed(() => [
  { value: 'manual_disable', label: 'Eigenregelung', disabled: condition.value === 'vehicle_charging' },
  { value: 'manual_limit', label: 'Regelmodus anwenden' },
  { value: 'manual_charge', label: 'Speicher aktiv laden', disabled: condition.value === 'vehicle_charging' },
])

const powerLimitModeOptions = [
  { value: 'mode_no_discharge', label: 'volle Entladesperre' },
  { value: 'mode_discharge_home_consumption', label: 'Nur Hausverbrauch entladen' },
  { value: 'mode_charge_pv_production', label: 'PV-Ertrag speichern' },
] as const

const MANUAL_MODE_TEXT: Record<string, string> = {
  manual_disable: 'Eigenregelung des Speichers',
  manual_charge: 'Speicher wird aktiv geladen',
}
const POWER_LIMIT_MODE_TEXT: Record<string, string> = {
  mode_no_discharge: 'Entladung gesperrt, Verbraucher werden aus Netz oder PV versorgt',
  mode_discharge_home_consumption: 'Speicher versorgt nur den Hausverbrauch, nicht die Fahrzeugladung',
  mode_charge_pv_production: 'PV-Ertrag wird im Speicher gespeichert, Verbraucher beziehen aus dem Netz',
}

function priceText(ctPerKwh: number): string {
  return `${formatMaxDecimals(ctPerKwh, 3)} ct/kWh`
}

function priceRangeText(): string {
  const lower = priceChargeActivated.value ? priceText(chargeLimit.value) : undefined
  const upper = priceLimitActivated.value ? priceText(priceLimit.value) : undefined
  if (lower && upper) return `Zwischen ${lower} und ${upper}`
  if (lower) return `Ab ${lower}`
  if (upper) return `Bis ${upper}`
  return 'Immer'
}

/** What the storage does right now with the chosen settings, one sentence per case. */
const activeBehavior = computed<string[]>(() => {
  const limitText = POWER_LIMIT_MODE_TEXT[powerLimitMode.value]
  if (condition.value === 'price_limit') {
    if (!mqttStore.electricityPriceControllable) return []
    const lines: string[] = []
    if (priceLimitActivated.value) lines.push(`Über ${priceText(priceLimit.value)}: Eigenregelung`)
    if (limitText) lines.push(`${priceRangeText()}: ${limitText}`)
    if (priceChargeActivated.value) lines.push(`Unter ${priceText(chargeLimit.value)}: Speicher wird aktiv geladen`)
    return lines.map((line) => `${line}.`)
  }
  const behavior = manualMode.value === 'manual_limit' ? limitText : MANUAL_MODE_TEXT[manualMode.value]
  if (!behavior) return []
  if (condition.value === 'vehicle_charging') {
    return [`Sobald ein Fahrzeug lädt oder ein gesteuerter Verbraucher Leistung bezieht: ${behavior}.`]
  }
  return [`Dauerhaft: ${behavior}.`]
})
</script>
