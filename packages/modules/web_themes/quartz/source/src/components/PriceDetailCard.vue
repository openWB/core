<template>
  <BaseModal
    :model-value="modelValue"
    title="Strompreis"
    :width="880"
    @update:model-value="$emit('update:modelValue', $event)"
  >
    <div
      v-if="flexibleTariffProvider || gridFeeProvider"
      class="info-box"
    >
      <div
        v-if="flexibleTariffProvider"
        class="info-row"
      >
        <span class="info-label">Stromtarif</span>
        <span>{{ flexibleTariffProvider.name }}</span>
      </div>
      <div
        v-if="gridFeeProvider"
        class="info-row"
      >
        <span class="info-label">Netzentgelte</span>
        <span>{{ gridFeeProvider.name }}</span>
      </div>
    </div>

    <div class="my-4 min-h-80">
      <ChartjsLine
        v-if="hasData"
        :data="chartData"
        :options="chartOptions"
      />
      <p
        v-else
        class="mode-note"
      >
        Keine Preisdaten verfügbar.
      </p>
    </div>

    <ModuleMessage
      v-if="statusMessages.length > 0"
      :fault-state="faultState"
      :messages="statusMessages"
    />
  </BaseModal>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Line as ChartjsLine } from 'vue-chartjs'
import { type ChartOptions, type ChartData } from 'chart.js'
import '@/utils/chartSetup'
import { cardChartOptions, timeTooltipTitle } from '@/utils/chartOptions'
import { useMqttStore } from '@/stores/mqtt-store'
import { getCssColor, shadeColor } from '@/utils/color'
import { eurPerWhToCtPerKwh, formatMaxDecimals } from '@/utils/format'
import { channelAvailable, configuredProvider, priceCutoff, SOURCE_CHANNELS, type PriceChannel } from '@/utils/priceChannels'
import { alignStepSeries } from '@/utils/stepSeries'
import { priceMarkerAnnotations } from '@/utils/priceMarkers'
import { usePriceMarkers } from '@/composables/usePriceMarkers'
import BaseModal from './BaseModal.vue'
import ModuleMessage from './ModuleMessage.vue'

defineProps<{ modelValue: boolean }>()
defineEmits<{ 'update:modelValue': [value: boolean] }>()

const mqttStore = useMqttStore()
const { markers } = usePriceMarkers()

const endOfToday = () => new Date().setHours(23, 59, 59, 999)

type Prices = Record<string, number>

// one extra step repeating the last value so the stepped line reaches the end
function toStepSeries(prices: Prices): { x: number; y: number }[] {
  const points = Object.entries(prices)
    .map(([timestamp, price]) => ({ x: Number(timestamp) * 1000, y: eurPerWhToCtPerKwh(price) }))
    .sort((a, b) => a.x - b.x)
  if (points.length === 0) return []
  const last = points[points.length - 1]
  const next = points.length > 1 ? last.x + (last.x - points[points.length - 2].x) - 1 : endOfToday()
  points.push({ x: Math.max(next, last.x), y: last.y })
  return points
}

const flexibleTariffProvider = computed(() => configuredProvider(mqttStore.flexibleTariffProvider()))
const gridFeeProvider = computed(() => configuredProvider(mqttStore.gridFeeProvider()))

const hardware = computed(() => ({
  inverter: mqttStore.pvConfigured,
  battery: mqttStore.batteryConfigured,
  bidi: mqttStore.bidiChargePointPresent,
}))

// the tariff and the grid fee always, the sources of the energy mix only with a provider and the matching hardware
const channels = computed<PriceChannel[]>(() => [
  ...(flexibleTariffProvider.value ? [{ key: 'flexible_tariff' as const, label: 'Stromtarif' }] : []),
  ...(gridFeeProvider.value ? [{ key: 'grid_fee' as const, label: 'Netzentgelt' }] : []),
  ...SOURCE_CHANNELS.filter(
    (channel) => configuredProvider(mqttStore.priceChannelProvider(channel.key)) && channelAvailable(channel, hardware.value),
  ),
])

// the combined price only differs from the tariff once grid fees are added
const showTotal = computed(() => Boolean(flexibleTariffProvider.value && gridFeeProvider.value))

const totalPoints = computed(() => (showTotal.value ? toStepSeries(mqttStore.electricityPrices) : []))

const channelPoints = computed(() => {
  const cutoff = priceCutoff(mqttStore.electricityPrices, endOfToday())
  return channels.value.map((channel) => {
    const prices = Object.fromEntries(
      Object.entries(mqttStore.priceChannelPrices(channel.key)).filter(
        ([timestamp]) => cutoff === null || Number(timestamp) * 1000 <= cutoff,
      ),
    )
    return toStepSeries(prices)
  })
})

const aligned = computed(() => alignStepSeries([totalPoints.value, ...channelPoints.value]))

const hasData = computed(() => aligned.value.some((series) => series.length > 0))

const faultState = computed(() => Math.max(mqttStore.flexibleTariffFaultState(), mqttStore.gridFeeFaultState()))

const statusMessages = computed(() => {
  const messages: string[] = []
  if (flexibleTariffProvider.value) {
    const state = mqttStore.flexibleTariffFaultState()
    messages.push(`Stromtarif: ${state > 0 ? mqttStore.flexibleTariffFaultMessage() : 'Kein Fehler.'}`)
  }
  if (gridFeeProvider.value) {
    const state = mqttStore.gridFeeFaultState()
    messages.push(`Netzentgelt: ${state > 0 ? mqttStore.gridFeeFaultMessage() : 'Kein Fehler.'}`)
  }
  return messages
})

const chartData = computed<ChartData<'line', { x: number; y: number }[]>>(() => {
  const tariffColor = getCssColor('--grid')
  const colors: Record<string, string> = { flexible_tariff: tariffColor, grid_fee: shadeColor(tariffColor, 35) }
  const datasets: ChartData<'line', { x: number; y: number }[]>['datasets'] = []
  if (totalPoints.value.length > 0) {
    datasets.push({
      label: 'Gesamtpreis',
      data: aligned.value[0],
      borderColor: getCssColor('--pv'),
      backgroundColor: 'transparent',
      stepped: true,
      pointRadius: 0,
      borderWidth: 1.5,
    })
  }
  channels.value.forEach((channel, index) => {
    datasets.push({
      label: channel.label,
      data: aligned.value[index + 1],
      borderColor: channel.color ?? colors[channel.key],
      backgroundColor: 'transparent',
      stepped: true,
      pointRadius: 0,
      borderWidth: 1.25,
      hidden: channel.hiddenByDefault,
    })
  })
  return { datasets }
})

const chartOptions = computed<ChartOptions<'line'>>(() =>
  cardChartOptions({
    yTitle: 'Preis [ct/kWh]',
    plugins: {
      legend: { display: true, position: 'top', labels: { color: getCssColor('--muted'), boxWidth: 12, font: { size: 11 } } },
      tooltip: {
        enabled: true,
        filter: (item) => Number.isFinite(item.parsed.y),
        callbacks: {
          title: timeTooltipTitle(),
          label: (item) => `${item.dataset.label}: ${formatMaxDecimals(item.parsed.y ?? 0, 1)} ct/kWh`,
        },
      },
      annotation: { annotations: priceMarkerAnnotations(markers.value) },
    },
  }),
)
</script>

