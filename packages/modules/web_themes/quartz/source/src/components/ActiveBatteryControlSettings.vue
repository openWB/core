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
      <p
        v-if="showHomeConsumptionNote"
        class="mode-note"
      >
        Gesteuerte Verbraucher zählen zum Hausverbrauch, sofern sie in ihren Einstellungen nicht auf „Nein“ bei „Im Hausverbrauch berücksichtigen“ stehen.
      </p>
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
          label="Regelmodus nur bei niedrigem Strompreis anwenden"
          :model-value="priceLimitActivated"
          @update:model-value="mqttStore.setBatteryPriceLimitActivated($event)"
        />
        <p class="mode-note">
          Ein: Bis zur Preisgrenze gilt der Regelmodus, darüber Eigenregelung. Aus: Der Regelmodus wird nie angewendet.
        </p>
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
          label="Regelmodus (gilt bis zur Preisgrenze)"
          :model-value="powerLimitMode"
          :options="powerLimitModeOptions"
          @update="mqttStore.setBatteryPowerLimitMode($event)"
        />
        <p
          v-if="showHomeConsumptionNote"
          class="mode-note"
        >
          Gesteuerte Verbraucher zählen zum Hausverbrauch, sofern sie in ihren Einstellungen nicht auf „Nein“ bei „Im Hausverbrauch berücksichtigen“ stehen.
        </p>
        <ToggleRow
          label="Speicher bei niedrigem Strompreis aktiv laden"
          :model-value="priceChargeActivated"
          @update:model-value="mqttStore.setBatteryPriceChargeActivated($event)"
        />
        <p class="mode-note">
          Gilt unabhängig vom Schalter oben und hat Vorrang vor dem Regelmodus.
        </p>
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
import { priceBands } from '@/utils/batteryPriceBehavior'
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

// both home-consumption modes cover consumers that count into the house consumption
const showHomeConsumptionNote = computed(
  () => powerLimitMode.value === 'mode_discharge_home_consumption' || powerLimitMode.value === 'mode_charge_pv_production',
)

const MANUAL_MODE_TEXT: Record<string, string> = {
  manual_disable: 'Eigenregelung des Speichers',
  manual_charge: 'Speicher wird aktiv geladen',
}
const POWER_LIMIT_MODE_TEXT: Record<string, string> = {
  mode_no_discharge: 'Entladung gesperrt, Verbraucher werden aus Netz oder PV versorgt',
  mode_discharge_home_consumption: 'Speicher versorgt nur den Hausverbrauch, Fahrzeuge und Verbraucher außerhalb des Hausverbrauchs nicht',
  mode_charge_pv_production:
    'Überschüssiger PV-Ertrag wird im Speicher gespeichert, bei zu wenig PV deckt der Speicher den Hausverbrauch, Fahrzeuge und Verbraucher außerhalb des Hausverbrauchs werden aus dem Netz versorgt',
}

function priceText(ctPerKwh: number): string {
  return `${formatMaxDecimals(ctPerKwh, 3)} ct/kWh`
}

/** What the storage does right now with the chosen settings, one sentence per case. */
const activeBehavior = computed<string[]>(() => {
  const limitText = POWER_LIMIT_MODE_TEXT[powerLimitMode.value]
  if (condition.value === 'price_limit') {
    if (!mqttStore.electricityPriceControllable) return []
    const bands = priceBands(priceLimitActivated.value, priceLimit.value, priceChargeActivated.value, chargeLimit.value)
    if (bands.length === 1) return ['Die Preisgrenzen sind nicht aktiv, der Speicher arbeitet in Eigenregelung.']
    const behaviorText = { charge: 'Speicher wird aktiv geladen', mode: limitText, self: MANUAL_MODE_TEXT.manual_disable }
    const lines = bands.flatMap((band, index) => {
      const text = behaviorText[band.behavior]
      if (!text) return []
      const previous = index > 0 ? bands[index - 1].upTo : null
      let range: string
      if (band.upTo === null) range = `Über ${priceText(previous ?? 0)}`
      else if (previous === null) range = `Bis ${priceText(band.upTo)}`
      else range = `Zwischen ${priceText(previous)} und ${priceText(band.upTo)}`
      return [`${range}: ${text}.`]
    })
    if (priceLimitActivated.value && !bands.some((band) => band.behavior === 'mode')) {
      lines.push('Der Regelmodus greift nie, weil die Grenze zum aktiven Laden nicht unter der Preisgrenze liegt.')
    }
    return lines
  }
  const behavior = manualMode.value === 'manual_limit' ? limitText : MANUAL_MODE_TEXT[manualMode.value]
  if (!behavior) return []
  if (condition.value === 'vehicle_charging') {
    return [`Sobald ein Fahrzeug lädt: ${behavior}.`]
  }
  return [`Dauerhaft: ${behavior}.`]
})
</script>
