<template>
  <BaseModal
    :model-value="modelValue"
    :title="`Einstellungen · ${name}`"
    @update:model-value="$emit('update:modelValue', $event)"
  >
    <p
      v-if="!template"
      class="mode-note"
    >
      Kein Fahrzeug an diesem Ladepunkt verbunden.
    </p>

    <template v-if="template">
      <BaseSegmentedControl
        variant="pill"
        class="mb-3.5"
        :model-value="mode"
        :options="chargeModes"
        @update="mqttStore.setChargePointChargeMode(props.chargePointId, $event)"
      />

      <div class="settings-box">
        <template v-if="mode === 'instant_charging'">
          <FieldSlider
            v-if="acChargingEnabled"
            label="Stromstärke"
            unit="A"
            :min="6"
            :max="32"
            :model-value="instant.current"
            @update="(v) => setField('chargemode.instant_charging.current', v)"
          />
          <FieldDcPower
            v-if="dcChargingEnabled"
            label="DC-Sollleistung"
            :min="-dcMaxPower"
            :max="dcMaxPower"
            :model-value="instant.dc_current"
            @update="(a) => setField('chargemode.instant_charging.dc_current', a)"
          />
          <BaseSegmentedControl
            v-if="acChargingEnabled"
            :model-value="instant.phases_to_use"
            :options="phaseOptions"
            @update="(v) => setField('chargemode.instant_charging.phases_to_use', v)"
          />
          <LimitFields
            :limit="instant.limit"
            :soc-available="socAvailable"
            field-prefix="chargemode.instant_charging.limit"
            @set="setField"
          />
        </template>

        <template v-else-if="mode === 'pv_charging'">
          <FieldSlider
            v-if="acChargingEnabled"
            label="Minimaler Dauerstrom"
            unit="A"
            :min="0"
            :max="16"
            :discrete-values="MIN_CURRENT_STEPS"
            :off-value="0"
            :model-value="pv.min_current"
            @update="(v) => setField('chargemode.pv_charging.min_current', v)"
          />
          <FieldDcPower
            v-if="dcChargingEnabled"
            label="Minimaler DC-Dauerleistung"
            :min="0"
            :max="300"
            :model-value="pv.dc_min_current"
            @update="(a) => setField('chargemode.pv_charging.dc_min_current', a)"
          />
          <BaseSegmentedControl
            v-if="acChargingEnabled"
            label="Anzahl Phasen bei Überschuss"
            :model-value="pv.phases_to_use"
            :options="phaseOptionsWithAuto"
            @update="(v) => setField('chargemode.pv_charging.phases_to_use', v)"
          />
          <template v-if="socAvailable">
            <FieldSlider
              label="Mindest-SoC für das Fahrzeug"
              unit="%"
              :min="0"
              :max="100"
              :model-value="pv.min_soc"
              @update="(v) => setField('chargemode.pv_charging.min_soc', v)"
            />
            <FieldSlider
              v-if="acChargingEnabled"
              label="Mindest-SoC-Strom"
              unit="A"
              :min="6"
              :max="32"
              :model-value="pv.min_soc_current"
              @update="(v) => setField('chargemode.pv_charging.min_soc_current', v)"
            />
            <FieldDcPower
              v-if="dcChargingEnabled"
              label="DC Mindest-SoC-Leistung"
              :min="0"
              :max="300"
              :model-value="pv.dc_min_soc_current"
              @update="(a) => setField('chargemode.pv_charging.dc_min_soc_current', a)"
            />
            <BaseSegmentedControl
              v-if="acChargingEnabled"
              label="Anzahl Phasen Mindest-SoC"
              :model-value="pv.phases_to_use_min_soc"
              :options="phaseOptionsWithAuto"
              @update="(v) => setField('chargemode.pv_charging.phases_to_use_min_soc', v)"
            />
          </template>
          <LimitFields
            :limit="pv.limit"
            :soc-available="socAvailable"
            field-prefix="chargemode.pv_charging.limit"
            @set="setField"
          />
        </template>

        <template v-else-if="mode === 'eco_charging'">
          <FieldSlider
            v-if="acChargingEnabled"
            label="Minimaler Dauerstrom unter der Preisgrenze"
            unit="A"
            :min="6"
            :max="32"
            :model-value="eco.current"
            @update="(v) => setField('chargemode.eco_charging.current', v)"
          />
          <FieldDcPower
            v-if="dcChargingEnabled"
            label="Minimale Dauerleistung unter der Preisgrenze"
            :min="4"
            :max="300"
            :model-value="eco.dc_current"
            @update="(a) => setField('chargemode.eco_charging.dc_current', a)"
          />
          <BaseSegmentedControl
            v-if="acChargingEnabled"
            label="Anzahl Phasen bei Überschuss"
            :model-value="eco.phases_to_use"
            :options="phaseOptionsWithAuto"
            @update="(v) => setField('chargemode.eco_charging.phases_to_use', v)"
          />
          <template v-if="mqttStore.electricityPriceControllable">
            <FieldSlider
              label="Preisgrenze"
              unit="ct/kWh"
              :min="ECO_PRICE_MIN"
              :max="ECO_PRICE_MAX"
              :step="0.1"
              :decimals="1"
              :model-value="eurPerWhToCtPerKwh(eco.max_price)"
              @update="(v) => setField('chargemode.eco_charging.max_price', ctPerKwhToEurPerWh(v))"
            />
            <EcoPriceHint
              :model-value="eurPerWhToCtPerKwh(eco.max_price)"
              :power-kw="ecoPowerKw"
              :max-kwh="ecoCap?.kwh"
              :cap-label="ecoCap?.reason === 'soc' ? 'SoC-Limit' : 'Mengenlimit'"
              :soc-percent-per-kwh="ecoSocPerKwh"
              :soc="vehicleSoc"
              :soc-limited="eco.limit.selected === 'soc' && ecoCap?.reason !== 'soc'"
              @update:model-value="(v) => setField('chargemode.eco_charging.max_price', ctPerKwhToEurPerWh(v))"
            />
            <ElectricityTariffChart
              :model-value="eurPerWhToCtPerKwh(eco.max_price)"
              @update:model-value="(v) => setField('chargemode.eco_charging.max_price', ctPerKwhToEurPerWh(v))"
            />
          </template>
          <LimitFields
            :limit="eco.limit"
            :soc-available="socAvailable"
            field-prefix="chargemode.eco_charging.limit"
            @set="setField"
          />
        </template>

        <p
          v-else-if="mode === 'stop'"
          class="mode-note mb-0"
        >
          Für „Stop“ gibt es keine weiteren Einstellungen.
        </p>

        <ScheduledChargingPlans
          v-else-if="mode === 'scheduled_charging'"
          :charge-point-id="props.chargePointId"
        />
      </div>

      <div
        v-if="mode !== 'stop'"
        class="settings-box"
      >
        <ToggleRow
          label="Zeitladen"
          :model-value="template.time_charging.active"
          @update:model-value="setField('time_charging.active', $event)"
        />
        <TimeChargingPlans
          v-if="template.time_charging.active"
          :charge-point-id="props.chargePointId"
        />
      </div>
    </template>
  </BaseModal>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted } from 'vue'
import { useChargePointCaps } from '@/composables/useChargePointCaps'
import { useMqttStore, type Limit } from '@/stores/mqtt-store'
import { eurPerWhToCtPerKwh, ctPerKwhToEurPerWh, dcAmpsToExactKw } from '@/utils/format'
import { chargeModes, phaseOptions, phaseOptionsWithAuto } from '@/utils/chargeModes'
import FieldDcPower from './FieldDcPower.vue'
import BaseModal from './BaseModal.vue'
import FieldSlider from './FieldSlider.vue'
import BaseSegmentedControl from './BaseSegmentedControl.vue'
import LimitFields from './LimitFields.vue'
import ScheduledChargingPlans from './ScheduledChargingPlans.vue'
import TimeChargingPlans from './TimeChargingPlans.vue'
import ElectricityTariffChart from './ElectricityTariffChart.vue'
import EcoPriceHint from './EcoPriceHint.vue'
import { ECO_PRICE_MIN, ECO_PRICE_MAX } from '@/utils/priceEnergy'
import ToggleRow from './ToggleRow.vue'

const props = defineProps<{ chargePointId: number; modelValue: boolean }>()
defineEmits<{ 'update:modelValue': [value: boolean] }>()

const mqttStore = useMqttStore()
onMounted(() => mqttStore.subscribeEvTemplates())
onUnmounted(() => mqttStore.unsubscribeEvTemplates())
const { acChargingEnabled, dcChargingEnabled, dcMaxPower, socAvailable } = useChargePointCaps(() => props.chargePointId)

const name = computed(() => mqttStore.chargePointName(props.chargePointId))
const template = computed(() => mqttStore.chargePointChargeTemplate(props.chargePointId))
const mode = computed(() => template.value?.chargemode.selected)


// only narrows the type while the template loads, never shown
const DEFAULT_LIMIT: Limit = { selected: 'none', soc: 50, amount: 50000 }

// "Aus" or 6-16 A: continuous charging below 6 A is not possible (IEC 61851)
const MIN_CURRENT_STEPS = [0, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16]
const instant = computed(
  () => template.value?.chargemode.instant_charging ?? { current: 16, dc_current: 145, phases_to_use: 3, limit: DEFAULT_LIMIT },
)
const pv = computed(
  () =>
    template.value?.chargemode.pv_charging ?? {
      min_current: 0,
      dc_min_current: 145,
      min_soc: 0,
      min_soc_current: 10,
      dc_min_soc_current: 145,
      phases_to_use: 0,
      phases_to_use_min_soc: 3,
      limit: DEFAULT_LIMIT,
    },
)
const eco = computed(
  () =>
    template.value?.chargemode.eco_charging ?? {
      current: 6,
      dc_current: 145,
      max_price: 0.0002,
      phases_to_use: 3,
      limit: DEFAULT_LIMIT,
    },
)

// power in a cheap slot: the backend charges with the eco current on as many phases as wiring and vehicle allow
const ecoPowerKw = computed(() =>
  acChargingEnabled.value
    ? (eco.value.current * 230 * mqttStore.chargePointMaxPhases(props.chargePointId)) / 1000
    : dcAmpsToExactKw(eco.value.dc_current),
)

const ecoSocPerKwh = computed(() => mqttStore.chargePointSocPercentPerKwh(props.chargePointId))
const vehicleSoc = computed(() => mqttStore.chargePointConnectedVehicleSoc(props.chargePointId)?.soc)

// what the amount or SoC limit still allows in this session (the smaller one), and which of them it is
const ecoCap = computed<{ kwh: number; reason: 'amount' | 'soc' } | undefined>(() => {
  const limit = eco.value.limit
  if (limit.selected === 'amount') {
    const kwh = limit.amount / 1000 - mqttStore.chargePointEnergyChargedPlugged(props.chargePointId)
    return { kwh: Math.max(0, kwh), reason: 'amount' }
  }
  if (limit.selected === 'soc' && ecoSocPerKwh.value !== undefined && vehicleSoc.value !== undefined) {
    return { kwh: Math.max(0, (limit.soc - vehicleSoc.value) / ecoSocPerKwh.value), reason: 'soc' }
  }
  return undefined
})

function setField(path: string, value: unknown): void {
  mqttStore.setChargePointChargeTemplateField(props.chargePointId, path, value)
}
</script>
