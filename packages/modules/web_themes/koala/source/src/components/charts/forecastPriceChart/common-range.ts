import { forecastRange } from '../forecastChart/forecast-data';
import type { ForecastPoint } from '../forecastChart/forecast-data';
import { priceIntervalEnd } from '../electricityPriceChart/price-data';
import type { PricePoint } from '../electricityPriceChart/price-data';

/**
 * Show the outlook from now through the latest available end of any enabled series.
 * @param forecast Timestamp-sorted PV samples.
 * @param prices Independently timestamp-sorted total-price, tariff and grid-fee series.
 * @param now Inclusive chart start in Unix milliseconds, also defining the two-day PV window.
 * @param forecastConfigured Whether PV forecasting is configured.
 * @param pricesConfigured Whether electricity pricing is configured.
 * @returns Inclusive bounds starting at now, or null when no future drawable range exists.
 */
export function outlookRange(
  forecast: ForecastPoint[],
  prices: PricePoint[][],
  now: number,
  forecastConfigured: boolean,
  pricesConfigured: boolean,
): { start: number; end: number } | null {
  const ends: number[] = [];
  if (forecastConfigured) {
    const first = forecast[0];
    const last = forecast.at(-1);
    if (first && last) {
      const days = forecastRange(now);
      const start = Math.max(days.start, first.x);
      const end = Math.min(days.end - 1, last.x);
      if (start < end) ends.push(end);
    }
  }

  if (pricesConfigured) {
    for (const series of prices) {
      const first = series[0];
      const end = priceIntervalEnd(series);
      if (first && end !== null && first.x < end - 1) ends.push(end - 1);
    }
  }
  const end = Math.max(...ends);
  return now < end ? { start: now, end } : null;
}
