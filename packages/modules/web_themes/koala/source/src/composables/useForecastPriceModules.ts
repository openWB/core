import { computed } from 'vue';
import { useMqttStore } from 'src/stores/mqtt-store';

/** Return reactive module availability and the matching forecast/price view title. */
export function useForecastPriceModules() {
  const mqttStore = useMqttStore();
  /** Check whether the backend explicitly enables PV forecasting. */
  const forecastConfigured = computed(
    () => mqttStore.getValue('openWB/optional/forecast/configured') === true,
  );
  /** Check whether the backend explicitly enables electricity pricing. */
  const pricesConfigured = computed(
    () => mqttStore.getValue('openWB/optional/ep/configured') === true,
  );
  /** Select the title for the configured combination of forecast and price modules. */
  const title = computed(() =>
    forecastConfigured.value && pricesConfigured.value
      ? 'PV-Prognose & Strompreise'
      : forecastConfigured.value
        ? 'PV-Prognose'
        : 'Strompreise',
  );
  return { forecastConfigured, pricesConfigured, title };
}
