<template>
  <div
    v-if="series.length > 0"
    class="my-2 text-[13px]"
  >
    <div class="flex items-center justify-between gap-2">
      <span
        class="text-muted"
        :title="hintTitle"
      >
        <template v-if="maxKwh !== undefined && maxKwh <= 0">{{ capLabel }} erreicht</template>
        <template v-else-if="powerKw > 0 && energy.kwh <= 0">Keine günstigen Zeitfenster</template>
        <template v-else-if="powerKw > 0">
          ≈ {{ formatFixed(energy.kwh, 0) }} kWh{{ socGain }} bis {{ untilLabel }}{{ energy.capped ? ` (${capLabel})` : '' }}
        </template>
      </span>
      <span class="flex flex-none gap-1">
        <BaseButton
          variant="outline"
          class="stepper"
          aria-label="Preisgrenze auf das nächste günstigere Zeitfenster senken"
          :disabled="lower === undefined"
          @click="emit('update:modelValue', lower!)"
        >
          − Zeitfenster
        </BaseButton>
        <BaseButton
          variant="outline"
          class="stepper"
          aria-label="Preisgrenze um das nächste teurere Zeitfenster erhöhen"
          :disabled="higher === undefined"
          @click="emit('update:modelValue', higher!)"
        >
          + Zeitfenster
        </BaseButton>
      </span>
    </div>
    <p
      v-if="energy.kwh > 0"
      class="mt-1 text-xs text-muted"
    >
      Ø {{ formatFixed(energy.average, 1) }} ct/kWh · ≈ {{ formatFixed(energy.cost, 2) }} €{{ socLimited ? ' · SoC-Limit nicht berücksichtigt' : '' }}
    </p>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { useMqttStore } from '@/stores/mqtt-store'
import { eurPerWhToCtPerKwh, formatFixed } from '@/utils/format'
import { chargeableEnergy, stepLimit } from '@/utils/priceEnergy'
import BaseButton from './BaseButton.vue'

/**
 * The price limit in ct/kWh and the power the vehicle charges with in a cheap slot. `maxKwh` is what an amount or SoC limit
 * still allows (`capLabel` names it); a SoC limit that cannot be converted to kWh is only noted via `socLimited`.
 */
const props = withDefaults(
  defineProps<{
    modelValue: number
    powerKw: number
    maxKwh?: number
    capLabel?: string
    /** SoC the vehicle gains per kWh; without it no SoC is shown. */
    socPercentPerKwh?: number
    soc?: number
    socLimited?: boolean
  }>(),
  { maxKwh: undefined, capLabel: 'Mengenlimit', socPercentPerKwh: undefined, soc: undefined },
)
const emit = defineEmits<{ 'update:modelValue': [value: number] }>()

const mqttStore = useMqttStore()

const now = ref(Date.now())
const ticker = setInterval(() => (now.value = Date.now()), 60_000)
onBeforeUnmount(() => clearInterval(ticker))

const series = computed(() =>
  Object.entries(mqttStore.electricityPrices)
    .map(([timestamp, price]) => ({ x: Number(timestamp) * 1000, y: eurPerWhToCtPerKwh(price) }))
    .sort((a, b) => a.x - b.x),
)
const energy = computed(() =>
  chargeableEnergy(series.value, props.modelValue, props.powerKw, now.value, props.maxKwh),
)
const hintTitle = computed(() =>
  props.maxKwh === undefined
    ? 'Obergrenze: das Fahrzeug kann weniger Leistung aufnehmen, und ein Ladelimit beendet die Ladung früher.'
    : 'Geladen wird in den ersten Zeitfenstern unter der Preisgrenze, bis das Mengenlimit erreicht ist.',
)
const socGain = computed(() => {
  if (props.socPercentPerKwh === undefined) return ''
  const gained = Math.min(energy.value.kwh * props.socPercentPerKwh, props.soc === undefined ? Infinity : 100 - props.soc)
  return ` (+${formatFixed(gained, 0)} % SoC)`
})
const untilLabel = computed(() =>
  new Date(energy.value.until).toLocaleString(undefined, { weekday: 'short', hour: '2-digit', minute: '2-digit' }),
)
const lower = computed(() => stepLimit(series.value, props.modelValue, -1, now.value))
const higher = computed(() => stepLimit(series.value, props.modelValue, 1, now.value))
</script>

<style scoped>
.stepper {
  height: 32px;
  white-space: nowrap;
}
</style>
