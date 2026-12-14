import { defineStore } from 'pinia';
import { computed, ref, watch } from 'vue';
import { useQuasar } from 'quasar';
import {
  PRICE_TARIFF_KEY,
  PRICE_GRID_FEE_KEY,
} from 'src/components/charts/forecastPriceChart/forecast-price-model';

export const historyChartHeights = [
  { label: 'Klein', value: 300 },
  { label: 'Mittel', value: 500 },
  { label: 'Groß', value: 800 },
];

/** Provide browser-local display preferences and transient chart interaction state. */
export const useLocalDataStore = defineStore('localData', () => {
  const $q = useQuasar();

  // Display preferences belong to this browser, not the openWB configuration.
  // Browser storage can be unavailable (blocked site data, policies, full
  // quota) and then throws. Every access goes through these two helpers so
  // that the store, and with it the whole UI, still loads with defaults.
  /** Read a saved preference, returning null when browser storage is unavailable. */
  const readStorage = (key: string): string | null => {
    try {
      return localStorage.getItem(key);
    } catch {
      return null;
    }
  };
  /** Save a preference when browser storage permits it; otherwise retain memory state. */
  const writeStorage = (key: string, value: string) => {
    try {
      localStorage.setItem(key, value);
    } catch {
      // Keep the value in memory only.
    }
  };
  /**
   * Initialize a ref from browser storage and persist subsequent deep changes.
   * @param key Browser-storage preference key.
   * @param fallback Initial value when the saved preference is missing or invalid.
   * @param parse Decode a saved string; undefined or an exception selects the fallback.
   * @returns A reactive preference that remains usable if storage is unavailable.
   */
  const persistedRef = <T>(
    key: string,
    fallback: T,
    parse: (value: string) => T | undefined,
  ) => {
    let initialValue = fallback;
    const saved = readStorage(key);
    if (saved !== null) {
      try {
        initialValue = parse(saved) ?? fallback;
      } catch {
        // Invalid saved value, keep the fallback.
      }
    }
    const preference = ref(initialValue);
    watch(
      preference,
      (value) =>
        writeStorage(
          key,
          Array.isArray(value) ? JSON.stringify(value) : String(value),
        ),
      { deep: true },
    );
    return preference;
  };
  /** Decode a saved string array, returning undefined for other JSON value shapes. */
  const parseList = (saved: string): string[] | undefined => {
    const value: unknown = JSON.parse(saved);
    return Array.isArray(value) &&
      value.every((item) => typeof item === 'string')
      ? value
      : undefined;
  };

  const defaultSlides = [
    'daily_totals',
    'history_chart',
    'flow_diagram',
    'sankey_chart',
    'forecast_price_chart',
  ];
  const defaultDeviceSections = [
    'charge-points',
    'vehicles',
    'batteries',
    'consumers',
  ];

  const desktopOverview = persistedRef(
    'koala-desktop-overview',
    true,
    (value) => value !== 'false',
  );
  /** Apply the saved dashboard preference only on screens wider than the small breakpoint. */
  const showDesktopOverview = computed(
    () => desktopOverview.value && $q.screen.gt.sm,
  );
  const desktopSlides = persistedRef(
    'koala-desktop-slides',
    [...defaultSlides],
    parseList,
  );
  const additionalChartsOpen = ref(false);
  const dashboardVisual = persistedRef(
    'koala-dashboard-visual',
    'flow_diagram',
    (value) => value || undefined,
  );
  const historyChartHeight = persistedRef(
    'koala-history-height',
    500,
    (value) => {
      const height = Number(value);
      if (!Number.isFinite(height) || height <= 0) return undefined;
      return historyChartHeights.reduce((closest, option) =>
        Math.abs(option.value - height) < Math.abs(closest.value - height)
          ? option
          : closest,
      ).value;
    },
  );
  // Open tiles of the desktop daily totals strip only; the mobile carousel
  // keeps its own, unsaved expansion state.
  const expandedDailyTotals = persistedRef<string[]>(
    'koala-expanded-daily-totals',
    [],
    parseList,
  );
  const dashboardDeviceSections = persistedRef(
    'koala-device-sections',
    [...defaultDeviceSections],
    parseList,
  );
  const deviceLayout = persistedRef<'grid' | 'sections'>(
    'koala-device-layout',
    'grid',
    (value) => (value === 'sections' ? 'sections' : 'grid'),
  );

  //////////////    Legend Visibility     ///////////////////////

  const legendVisibility = ref<Record<string, boolean>>({
    history_chart: !$q.platform.is.mobile,
    sankey_chart: !$q.platform.is.mobile,
  });
  /** Read a chart's legend state, defaulting to hidden on mobile platforms. */
  const isLegendVisible = (chart: string) =>
    legendVisibility.value[chart] ?? !$q.platform.is.mobile;

  /** Toggle only the named chart's legend without changing other charts. */
  const toggleLegendVisibility = (chart: string) => {
    legendVisibility.value[chart] = !isLegendVisible(chart);
  };

  //////////////    Legend Item Visibility     ///////////////////////

  const hiddenDatasets = ref<string[]>([]);

  // Keep outlook choices independent of history; price components start hidden.
  const hiddenForecastDatasets = ref<string[]>([
    PRICE_TARIFF_KEY,
    PRICE_GRID_FEE_KEY,
  ]);

  /** Read an outlook series' visibility independently of historical datasets. */
  const isForecastDatasetHidden = (datasetKey: string): boolean =>
    hiddenForecastDatasets.value.includes(datasetKey);

  /** Toggle only the named outlook series, retaining choices across view changes. */
  const toggleForecastDataset = (datasetKey: string) => {
    if (isForecastDatasetHidden(datasetKey)) {
      hiddenForecastDatasets.value = hiddenForecastDatasets.value.filter(
        (item) => item !== datasetKey,
      );
    } else {
      hiddenForecastDatasets.value.push(datasetKey);
    }
  };

  // Function to add a dataset to hidden list
  const hideDataset = (datasetKey: string) => {
    if (!hiddenDatasets.value.includes(datasetKey)) {
      hiddenDatasets.value.push(datasetKey);
    }
  };

  const showDataset = (datasetKey: string) => {
    hiddenDatasets.value = hiddenDatasets.value.filter(
      (item) => item !== datasetKey,
    );
  };

  const toggleDataset = (datasetKey: string) => {
    if (hiddenDatasets.value.includes(datasetKey)) {
      showDataset(datasetKey);
    } else {
      hideDataset(datasetKey);
    }
  };

  const isDatasetHidden = (datasetKey: string): boolean => {
    return hiddenDatasets.value.includes(datasetKey);
  };

  return {
    dashboardVisual,
    expandedDailyTotals,
    deviceLayout,
    historyChartHeight,
    dashboardDeviceSections,
    desktopOverview,
    showDesktopOverview,
    desktopSlides,
    additionalChartsOpen,
    hiddenDatasets,
    hiddenForecastDatasets,
    isForecastDatasetHidden,
    toggleForecastDataset,
    isDatasetHidden,
    toggleDataset,
    hideDataset,
    showDataset,
    isLegendVisible,
    toggleLegendVisibility,
  };
});
