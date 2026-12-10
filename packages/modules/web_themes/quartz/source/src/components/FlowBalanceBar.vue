<template>
  <div class="px-1 pb-1.5">
    <template v-if="sources.length > 0 || sinks.length > 0">
      <FlowBar
        :segments="sources"
        :total="sourceTotal"
      />

      <FlowBar
        class="mt-2.5"
        :segments="sinks"
        :total="sinkTotal"
      />
    </template>
    <p
      v-else
      class="py-10 text-center text-sm text-muted"
    >
      {{ mqttStore.liveValuesReceived ? 'Aktuell kein Energiefluss.' : 'Keine Daten.' }}
    </p>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useMqttStore } from '@/stores/mqtt-store'
import { useCounters } from '@/composables/useCounters'
import { useConsumers } from '@/composables/useConsumers'
import type { FlowSegment } from '@/types/flow'
import FlowBar from './FlowBar.vue'

const mqttStore = useMqttStore()
const { counterPower: counterSumPower } = useCounters()
const { visibleConsumerPower } = useConsumers()

// live snapshot: two proportional bars, not a time series
interface Flow {
  sourceLabel?: string
  sinkLabel?: string
  /** positive = energy flows into the system (a source), negative = out of it (a sink) */
  supply: number
  colorVar: string
  hatched?: boolean
}

const flows = computed<Flow[]>(() => [
  { sourceLabel: 'PV', supply: mqttStore.pvPower, colorVar: 'pv' },
  { sourceLabel: 'Netz-Bezug', sinkLabel: 'Netz-Einspeisung', supply: mqttStore.gridPower, colorVar: 'grid' },
  { sourceLabel: 'Speicher', sinkLabel: 'Speicher', supply: -mqttStore.batteryPower, colorVar: 'battery' },
  { sourceLabel: 'Ladepunkte (V2H)', sinkLabel: 'Ladepunkte', supply: -mqttStore.chargePointSumPower, colorVar: 'chargepoint' },
  { sourceLabel: 'Zähler', sinkLabel: 'Zähler', supply: -counterSumPower.value, colorVar: 'grid', hatched: true },
  { sinkLabel: 'Haus', supply: -mqttStore.houseConsumption, colorVar: 'consumption' },
  { sinkLabel: 'Verbraucher', supply: -visibleConsumerPower.value, colorVar: 'consumer' },
])

function segmentsOf(side: 'source' | 'sink'): FlowSegment[] {
  return flows.value
    .flatMap((flow) => {
      const label = side === 'source' ? flow.sourceLabel : flow.sinkLabel
      const value = side === 'source' ? flow.supply : -flow.supply
      return label && value > 0 ? [{ label, value, colorVar: flow.colorVar, hatched: flow.hatched }] : []
    })
    .sort((a, b) => a.value - b.value)
}

const sources = computed(() => segmentsOf('source'))
const sinks = computed(() => segmentsOf('sink'))
const sourceTotal = computed(() => sources.value.reduce((sum, s) => sum + s.value, 0))
const sinkTotal = computed(() => sinks.value.reduce((sum, s) => sum + s.value, 0))
</script>
