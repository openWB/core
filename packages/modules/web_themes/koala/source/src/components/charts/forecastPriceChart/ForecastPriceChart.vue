<template>
  <div
    class="chart-container forecast-price-chart"
    :class="{
      'forecast-price-slider': !props.dashboard,
      'forecast-price-content': props.fitContent,
    }"
  >
    <header class="combined-header">
      <h2 class="text-subtitle1 text-weight-bold q-ma-none combined-title">
        <q-icon v-if="forecastConfigured" :name="fasCloudSun" size="sm" />
        <q-icon v-if="pricesConfigured" :name="fasRankingStar" size="sm" />
        {{ title }}
      </h2>
    </header>
    <div class="combined-summary">
      <dl v-if="forecastConfigured">
        <div>
          <dt>PV-Anbieter:</dt>
          <dd>{{ forecastProvider || 'Noch nicht verfügbar' }}</dd>
        </div>
        <div>
          <dt>Aktuell ({{ currentTime }} Uhr):</dt>
          <dd>{{ format(currentForecast) }} kW</dd>
        </div>
        <div>
          <dt>Heute gesamt:</dt>
          <dd>{{ format(todayEnergy) }} kWh</dd>
        </div>
        <div>
          <dt>Morgen gesamt:</dt>
          <dd>{{ format(tomorrowEnergy) }} kWh</dd>
        </div>
      </dl>
      <dl v-if="pricesConfigured">
        <div v-for="provider in priceProviders" :key="provider.key">
          <dt>{{ provider.label }}:</dt>
          <dd>{{ provider.name || 'Noch nicht verfügbar' }}</dd>
        </div>
        <div>
          <dt>Aktueller Gesamtpreis ({{ currentTime }} Uhr):</dt>
          <dd>{{ format(price) }} ct/kWh</dd>
        </div>
      </dl>
    </div>
    <div class="combined-plot">
      <ChartjsLine
        v-if="hasData && fontsReady"
        :data="chartData"
        :options="chartOptions"
        :plugins="chartPlugins"
        dataset-id-key="key"
      />
      <div v-else-if="!hasData" class="combined-empty text-grey" role="status">
        {{ emptyMessage }}
      </div>
    </div>
    <div v-if="statuses.length" class="combined-messages">
      <div
        v-for="status in statuses"
        :key="status.key"
        class="combined-status"
        role="status"
      >
        <q-icon :name="status.icon" :color="status.color" size="xs" />
        <span>{{ status.label }} – {{ status.message }}</span>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref } from 'vue';
import { getCssVar, useQuasar } from 'quasar';
import { fasCloudSun, fasRankingStar } from '@quasar/extras/fontawesome-v7';
import { Line as ChartjsLine } from 'vue-chartjs';
import {
  Chart,
  LineController,
  LineElement,
  PointElement,
  LinearScale,
  TimeScale,
  Tooltip,
  Legend,
  Filler,
} from 'chart.js';
import type { ChartData, ChartOptions, Plugin } from 'chart.js';
import 'chartjs-adapter-luxon';
import { useMqttStore } from 'src/stores/mqtt-store';
import { useLocalDataStore } from 'src/stores/localData-store';
import {
  FORECAST_PV_KEY,
  PRICE_TOTAL_KEY,
  PRICE_TARIFF_KEY,
  PRICE_GRID_FEE_KEY,
  type ForecastPriceDataset,
} from './forecast-price-model';
import { forecastNumber, forecastPoints } from '../forecastChart/forecast-data';
import { currentPrice, pricePoints } from '../electricityPriceChart/price-data';
import {
  timeSeriesAxisFont,
  timeSeriesTooltip,
  wrapTooltipLabel,
} from '../time-series-options';
import { outlookRange } from './common-range';
import { outlookHourTicks, outlookLabelStep } from './outlook-axis';
import { useForecastPriceModules } from 'src/composables/useForecastPriceModules';
import {
  forecastValueAt,
  outlookTimeline,
  forecastOnTimeline,
  pricesOnTimeline,
} from './outlook-series';

Chart.register(
  LineController,
  LineElement,
  PointElement,
  LinearScale,
  TimeScale,
  Tooltip,
  Legend,
  Filler,
);

const props = defineProps<{ dashboard?: boolean; fitContent?: boolean }>();
const mqttStore = useMqttStore();
const localDataStore = useLocalDataStore();
const $q = useQuasar();
const { forecastConfigured, pricesConfigured, title } =
  useForecastPriceModules();
/** Read and subscribe to a topic below the PV-forecast module prefix. */
const forecastTopic = (suffix: string) =>
  mqttStore.getValue(`openWB/optional/forecast/${suffix}`);
/** Read and subscribe to a topic below the electricity-price module prefix. */
const priceTopic = (suffix: string) =>
  mqttStore.getValue(`openWB/optional/ep/${suffix}`);
const now = ref(Date.now());
/** Format the local summary clock in 24-hour time, independently of hover or locale. */
const currentTime = computed(() =>
  new Date(now.value).toLocaleTimeString(undefined, {
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  }),
);
const fontsReady = ref(false);
let timer: ReturnType<typeof setTimeout> | undefined;
/** Refresh current readouts and schedule the next update at the minute boundary. */
const updateClock = () => {
  now.value = Date.now();
  timer = setTimeout(updateClock, 60_000 - (now.value % 60_000));
};
onMounted(() => {
  const family = getComputedStyle(document.body).fontFamily;
  void Promise.allSettled(
    [400, 500, 700].map((weight) =>
      document.fonts.load(`${weight} 16px ${family}`),
    ),
  ).then(() => {
    fontsReady.value = true;
  });
  updateClock();
});
onBeforeUnmount(() => {
  clearTimeout(timer);
});

/** Extract a provider's string name, returning an empty string for incomplete data. */
const providerName = (provider: unknown) =>
  provider &&
  typeof provider === 'object' &&
  'name' in provider &&
  typeof provider.name === 'string'
    ? provider.name
    : '';
/** Resolve the configured PV forecast provider's display name. */
const forecastProvider = computed(() =>
  providerName(forecastTopic('provider')),
);
/** Parse available PV samples for the current two-day forecast window. */
const points = computed(() =>
  forecastConfigured.value
    ? forecastPoints(forecastTopic('get/values'), now.value)
    : [],
);
/** Interpolate current PV power from the same curve displayed in the chart. */
const currentForecast = computed(() =>
  forecastValueAt(points.value, now.value),
);
/** Read today's forecast energy in kWh, preserving unavailable data as null. */
const todayEnergy = computed(() =>
  forecastNumber(forecastTopic('get/today_kwh')),
);
/** Read tomorrow's forecast energy in kWh, preserving unavailable data as null. */
const tomorrowEnergy = computed(() =>
  forecastNumber(forecastTopic('get/tomorrow_kwh')),
);
/** Resolve central CSS colors for canvas drawing, refreshing when the theme changes. */
const chartColors = computed(() => {
  void $q.dark.isActive;
  return {
    forecastStroke: getCssVar('forecast-pv-stroke') ?? '',
    forecastFill: getCssVar('forecast-pv-fill') ?? '',
    totalPrice: getCssVar('price-total-stroke') ?? '',
    tariff: getCssVar('price-tariff-stroke') ?? '',
    gridFee: getCssVar('price-grid-fee-stroke') ?? '',
    grid: getCssVar('forecast-price-grid') ?? '',
  };
});
const chartPlugins: Plugin<'line'>[] = [
  {
    id: 'forecastPriceDisplay',
    /** Reapply shared visibility, including after updates from another chart instance. */
    beforeUpdate(chart) {
      chart.data.datasets.forEach((dataset, index) => {
        const { key } = dataset as ForecastPriceDataset;
        chart.setDatasetVisibility(
          index,
          !localDataStore.isForecastDatasetHidden(key),
        );
      });
    },
  },
];
/** List configured tariff and grid-fee providers with labels and central series colors. */
const priceProviders = computed(() =>
  !pricesConfigured.value
    ? []
    : [
        {
          key: 'flexible_tariff',
          datasetKey: PRICE_TARIFF_KEY,
          label: 'Stromtarif',
          color: chartColors.value.tariff,
        },
        {
          key: 'grid_fee',
          datasetKey: PRICE_GRID_FEE_KEY,
          label: 'Netzentgelte',
          color: chartColors.value.gridFee,
        },
      ].flatMap((entry) => {
        const provider = priceTopic(`${entry.key}/provider`);
        return provider &&
          typeof provider === 'object' &&
          'type' in provider &&
          provider.type
          ? [{ ...entry, name: providerName(provider) }]
          : [];
      }),
);
/** Parse combined electricity prices into sorted ct/kWh intervals. */
const totalPrices = computed(() =>
  pricesConfigured.value ? pricePoints(priceTopic('get/prices')) : [],
);
/** Build independent total-price, tariff and fee series using their full available data. */
const priceSeries = computed(() => [
  {
    key: PRICE_TOTAL_KEY,
    label: 'Gesamtpreis',
    color: chartColors.value.totalPrice,
    points: totalPrices.value,
  },
  ...priceProviders.value.map((provider) => ({
    key: provider.datasetKey,
    label: provider.label,
    color: provider.color,
    points: pricePoints(priceTopic(`${provider.key}/get/prices`)),
  })),
]);
/** Resolve drawable bounds from the configured modules and their available data. */
const displayRange = computed(() =>
  outlookRange(
    points.value,
    priceSeries.value.map((series) => series.points),
    now.value,
    forecastConfigured.value,
    pricesConfigured.value,
  ),
);
/** Explain missing data for the configured module combination. */
const emptyMessage = computed(() =>
  forecastConfigured.value && pricesConfigured.value
    ? 'Noch keine PV-Prognose- oder Strompreisdaten vorhanden.'
    : forecastConfigured.value
      ? 'Noch keine PV-Prognosedaten für heute und morgen vorhanden.'
      : 'Noch keine Strompreisdaten vorhanden.',
);
/** Read the total price valid now without extending expired intervals. */
const price = computed(() => currentPrice(totalPrices.value, now.value));
/** Format a reading with two decimal places, or an em dash when unavailable. */
const format = (value: number | null) =>
  value === null
    ? '—'
    : value.toLocaleString(undefined, {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      });
/** Show only explicit module warnings/errors, omitting healthy or unavailable states. */
const statuses = computed(() =>
  [
    ...(forecastConfigured.value
      ? [
          {
            key: 'forecast',
            label: 'PV-Prognose',
            state: forecastTopic('get/fault_state'),
            message: forecastTopic('get/fault_str'),
          },
        ]
      : []),
    ...priceProviders.value.map((provider) => ({
      key: provider.key,
      label: provider.label,
      state: priceTopic(`${provider.key}/get/fault_state`),
      message: priceTopic(`${provider.key}/get/fault_str`),
    })),
  ].flatMap((entry) => {
    const state = forecastNumber(entry.state);
    if (state !== 1 && state !== 2) return [];
    const message =
      typeof entry.message === 'string' && entry.message.trim()
        ? entry.message
        : state === 1
          ? 'Warnung im Modul.'
          : 'Fehler im Modul.';
    return [
      {
        key: entry.key,
        label: entry.label,
        message,
        icon: state === 1 ? 'warning' : 'error',
        color: state === 1 ? 'warning' : 'negative',
      },
    ];
  }),
);

/** Merge PV samples and price interval boundaries into one shared tooltip timeline. */
const timeline = computed(() =>
  outlookTimeline(
    points.value,
    priceSeries.value.map((series) => series.points),
    displayRange.value,
    now.value,
  ),
);
/** Resample enabled PV and price datasets onto their shared timestamp axis. */
const chartData = computed<ChartData<'line'>>(() => {
  return {
    labels: outlookHourTicks(displayRange.value),
    datasets: [
      ...(forecastConfigured.value
        ? [
            {
              key: FORECAST_PV_KEY,
              hidden: localDataStore.isForecastDatasetHidden(FORECAST_PV_KEY),
              label: 'PV-Prognose',
              yAxisID: 'power',
              data: forecastOnTimeline(points.value, timeline.value),
              borderColor: chartColors.value.forecastStroke,
              backgroundColor: chartColors.value.forecastFill,
              fill: true,
              tension: 0,
              borderWidth: 2,
              pointRadius: 0,
              pointHoverRadius: 4,
            },
          ]
        : []),
      ...priceSeries.value
        .filter((series) => series.points.length)
        .map((series) => ({
          key: series.key,
          hidden: localDataStore.isForecastDatasetHidden(series.key),
          label: series.label,
          yAxisID: 'price',
          data: pricesOnTimeline(series.points, timeline.value),
          borderColor: series.color,
          backgroundColor: series.color,
          stepped: 'before' as const,
          fill: false,
          borderWidth: 2,
          pointRadius: 0,
          pointHoverRadius: 4,
        })),
    ],
  };
});
/** Report whether the available series form a drawable display range. */
const hasData = computed(() => displayRange.value !== null);
/** Build theme-aware axes and time-aligned tooltips for normal and dashboard views. */
const chartOptions = computed<ChartOptions<'line'>>(() => {
  void $q.dark.isActive;
  const color = getComputedStyle(document.body).color;
  const range = displayRange.value;
  const axisFont = props.dashboard ? timeSeriesAxisFont : undefined;
  const ticks = { color, font: axisFont, maxTicksLimit: 6 };
  return {
    responsive: true,
    maintainAspectRatio: false,
    animation: false,
    spanGaps: false,
    // Every series is sampled on the same timestamps, so index is time-safe.
    interaction: { mode: 'index', axis: 'x', intersect: false },
    plugins: {
      legend: {
        position: 'bottom',
        labels: { color, boxWidth: 16, font: axisFont },
        /** Store legend choices under stable keys shared by all outlook instances. */
        onClick: (_event, item, legend) => {
          if (item.datasetIndex === undefined) return;
          const dataset = legend.chart.data.datasets[
            item.datasetIndex
          ] as ForecastPriceDataset;
          localDataStore.toggleForecastDataset(dataset.key);
          legend.chart.update();
        },
      },
      tooltip: {
        ...(props.dashboard ? timeSeriesTooltip : {}),
        callbacks: {
          /** Format a series reading with its unit and wrap it to the chart width. */
          label: (context) => {
            const text = `${context.dataset.label}: ${format(context.parsed.y)} ${context.dataset.yAxisID === 'power' ? 'kW' : 'ct/kWh'}`;
            const canvas = context.chart.ctx;
            canvas.save();
            canvas.font = `${props.dashboard ? timeSeriesTooltip.bodyFont.size : Chart.defaults.font.size}px ${Chart.defaults.font.family}`;
            const lines = wrapTooltipLabel(
              text,
              canvas,
              Math.max(60, Math.min(480, context.chart.width - 64)),
            );
            canvas.restore();
            return lines;
          },
        },
      },
    },
    scales: {
      rightBoundary: {
        axis: 'y',
        type: 'linear',
        position: 'right',
        display: !forecastConfigured.value || !pricesConfigured.value,
        border: { color: chartColors.value.grid },
        grid: { display: false, drawTicks: false },
        ticks: { display: false },
      },
      x: {
        type: 'time',
        min: range?.start,
        max: range?.end,
        time: {
          unit: 'hour',
          displayFormats: { hour: 'dd.LL. HH:mm' },
          tooltipFormat: 'dd.LL.yyyy HH:mm',
        },
        ticks: {
          color,
          font: axisFont,
          padding: 8,
          source: 'labels',
          stepSize: 1,
          autoSkip: false,
          minRotation: 0,
          maxRotation: 0,
          /** Space date/24-hour time labels to fit, retaining all hourly tick marks. */
          callback: function (value, index) {
            const canvas = this.chart.ctx;
            canvas.save();
            canvas.font = `${axisFont?.size ?? Chart.defaults.font.size}px ${Chart.defaults.font.family}`;
            const labelWidth =
              Math.max(
                canvas.measureText('00.00.').width,
                canvas.measureText('00:00').width,
              ) + 24;
            canvas.restore();
            const step = outlookLabelStep(
              this.max - this.min,
              this.width,
              labelWidth,
            );
            if (index % step !== 0) return '';
            const date = new Date(Number(value));
            return [
              date.toLocaleDateString(undefined, {
                day: '2-digit',
                month: '2-digit',
              }),
              date.toLocaleTimeString(undefined, {
                hour: '2-digit',
                minute: '2-digit',
                hourCycle: 'h23',
              }),
            ];
          },
        },
        grid: {
          color: chartColors.value.grid,
          tickColor: color,
          tickWidth: 1,
          tickLength: 5,
          /** Draw full-height grid lines only at labelled hours. */
          lineWidth: (context) => (context.tick?.label ? 1 : 0),
        },
      },
      power: {
        display: forecastConfigured.value,
        type: 'linear',
        position: 'left',
        beginAtZero: true,
        ticks,
        title: {
          display: true,
          text: 'PV-Leistung [kW]',
          color,
          font: axisFont,
        },
        grid: {
          color: chartColors.value.grid,
        },
      },
      price: {
        display: pricesConfigured.value,
        type: 'linear',
        position: forecastConfigured.value ? 'right' : 'left',
        ticks,
        title: {
          display: true,
          text: 'Preis [ct/kWh]',
          color,
          font: axisFont,
        },
        grid: {
          drawOnChartArea: !forecastConfigured.value,
          color: chartColors.value.grid,
        },
      },
    },
  };
});
</script>

<style scoped>
.forecast-price-chart {
  display: flex;
  flex-direction: column;
  gap: 8px;
  width: 100%;
  height: 100%;
  min-height: 0;
  overflow-y: auto;
}
.forecast-price-slider {
  padding: 12px;
  background: var(--q-card-background);
  border-radius: 15px;
  filter: drop-shadow(0 0 0.3rem var(--q-chart-shadow));
}
.combined-header,
.combined-summary,
.combined-messages {
  flex: 0 0 auto;
}
.combined-title {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.combined-summary {
  display: flex;
  flex-wrap: wrap;
  align-items: start;
  justify-content: flex-start;
  gap: 12px 32px;
}
.combined-summary dl {
  display: grid;
  grid-template-columns: minmax(0, max-content) minmax(0, max-content);
  gap: 6px 16px;
  margin: 0;
  max-width: 100%;
  min-width: 0;
}
.combined-summary dl > div {
  display: contents;
}
.combined-summary dd {
  margin: 0;
  text-align: right;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  max-width: 22em;
  overflow-wrap: anywhere;
}
.combined-plot {
  position: relative;
  flex: 1 0 140px;
  min-height: 140px;
}
.combined-plot > canvas {
  width: 100% !important;
  height: 100% !important;
}
.forecast-price-content {
  height: auto;
  overflow: visible;
}
.forecast-price-content .combined-plot {
  flex: 0 0 260px;
}
.combined-empty {
  height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  text-align: center;
}
.combined-messages {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 24px;
}
.combined-status {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.combined-status > .q-icon {
  flex-shrink: 0;
}
.combined-status > span {
  min-width: 0;
}
</style>
