import type { ChartDataset } from 'chart.js';

export const FORECAST_PV_KEY = 'forecast-price-pv';
export const PRICE_TOTAL_KEY = 'forecast-price-total';
export const PRICE_TARIFF_KEY = 'forecast-price-tariff';
export const PRICE_GRID_FEE_KEY = 'forecast-price-grid-fee';

export type ForecastPriceDataset = ChartDataset<'line'> & { key: string };
