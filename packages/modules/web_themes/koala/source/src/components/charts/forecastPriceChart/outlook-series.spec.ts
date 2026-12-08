import { describe, expect, it } from 'vitest';
import { outlookRange } from './common-range';
import {
  forecastValueAt,
  outlookTimeline,
  forecastOnTimeline,
  pricesOnTimeline,
} from './outlook-series';

const hour = 3_600_000;
const forecast = [
  { x: 0, y: 0 },
  { x: hour, y: 4 },
  { x: 2 * hour, y: 2 },
];

describe('synchronized PV and price readouts', () => {
  it('interpolates the displayed PV curve instead of holding the previous hourly value', () => {
    expect(forecastValueAt(forecast, hour / 4)).toBe(1);
    expect(forecastValueAt(forecast, hour / 2)).toBe(2);
    expect(forecastValueAt(forecast, 1.5 * hour)).toBe(3);
    expect(forecastValueAt(forecast, 0)).toBe(0);
    expect(forecastValueAt(forecast, hour)).toBe(4);
  });

  it('never extrapolates missing PV values beyond the actual forecast', () => {
    expect(forecastValueAt(forecast, -1)).toBeNull();
    expect(forecastValueAt(forecast, 2 * hour + 1)).toBeNull();
    expect(forecastValueAt([], hour)).toBeNull();
  });

  it('pairs hour-based PV with quarter-hour tariffs at every tooltip index', () => {
    const prices = [0, 0.25, 0.5, 0.75].map((h, i) => ({
      x: h * hour,
      y: [10, 20, -5, 30][i],
    }));
    const timeline = outlookTimeline(
      forecast,
      [prices],
      { start: 0, end: hour - 1 },
      0,
    );
    const pv = forecastOnTimeline(forecast, timeline),
      tariff = pricesOnTimeline(prices, timeline);
    expect(pv.map((p) => p.x)).toEqual(tariff.map((p) => p.x));
    expect(pv.slice(0, 4).map((p) => p.y)).toEqual([0, 1, 2, 3]);
    expect(tariff.slice(0, 4).map((p) => p.y)).toEqual([10, 20, -5, 30]);
    expect(pv.every((p) => Number.isFinite(p.y))).toBe(true);
  });

  it('includes the current time so the summary and tooltip use the exact same PV value', () => {
    const now = hour / 3;
    const timeline = outlookTimeline(
      forecast,
      [],
      { start: 0, end: hour },
      now,
    );
    const pv = forecastOnTimeline(forecast, timeline);
    expect(pv.find((p) => p.x === now)?.y).toBe(forecastValueAt(forecast, now));
    expect(timeline).toEqual([0, now, hour]);
    expect(outlookTimeline(forecast, [], null, now)).toEqual([]);
  });

  it('preserves interval boundaries and does not invent zeros for unavailable components', () => {
    const prices = [
      { x: 0, y: 0 },
      { x: hour / 4, y: -2 },
    ];
    const timeline = outlookTimeline(
      forecast,
      [prices],
      { start: 0, end: hour },
      0,
    );
    const sampled = pricesOnTimeline(prices, timeline);
    expect(sampled.find((p) => p.x === hour / 2 - 1)?.y).toBe(-2);
    expect(sampled.find((p) => p.x === hour / 2)?.y).toBeNaN();
    expect(sampled.find((p) => p.x === 0)?.y).toBe(0);
    expect(forecastOnTimeline([], [0])[0].y).toBeNaN();
  });

  it('keeps tomorrow’s PV curve while prices stop at midnight without continuation or zeros', () => {
    const start = new Date(2026, 10, 18).getTime();
    const pv = [0, 12, 24, 36, 47].map((h) => ({
      x: start + h * hour,
      y: h === 36 ? 5 : 0,
    }));
    const prices = Array.from({ length: 96 }, (_, i) => ({
      x: start + (i * hour) / 4,
      y: 20,
    }));
    const timeline = outlookTimeline(
      pv,
      [prices],
      outlookRange(pv, [prices], start, true, true),
      start,
    );
    const sampledPv = forecastOnTimeline(pv, timeline);
    const sampledPrices = pricesOnTimeline(prices, timeline);
    expect(timeline.at(-1)).toBe(start + 47 * hour);
    expect(sampledPv.find((p) => p.x === start + 36 * hour)?.y).toBe(5);
    expect(sampledPrices.find((p) => p.x === start + 24 * hour - 1)?.y).toBe(
      20,
    );
    expect(
      sampledPrices
        .filter((p) => p.x >= start + 24 * hour)
        .every((p) => Number.isNaN(p.y)),
    ).toBe(true);
    expect(sampledPv.map((p) => p.x)).toEqual(sampledPrices.map((p) => p.x));
  });

  it('keeps later prices while leaving gaps before and after the real PV samples', () => {
    const start = new Date(2026, 10, 18).getTime();
    const pv = [
      { x: start + 8 * hour, y: 1 },
      { x: start + 12 * hour, y: 5 },
    ];
    const prices = Array.from({ length: 48 }, (_, h) => ({
      x: start + h * hour,
      y: 20,
    }));
    const timeline = outlookTimeline(
      pv,
      [prices],
      outlookRange(pv, [prices], start, true, true),
      start,
    );
    const sampledPv = forecastOnTimeline(pv, timeline);
    expect(timeline.at(-1)).toBe(start + 48 * hour - 1);
    expect(sampledPv.find((p) => p.x === start + 8 * hour)?.y).toBe(1);
    expect(sampledPv.find((p) => p.x === start + 12 * hour)?.y).toBe(5);
    expect(
      sampledPv
        .filter((p) => p.x < start + 8 * hour || p.x > start + 12 * hour)
        .every((p) => Number.isNaN(p.y)),
    ).toBe(true);
    expect(pricesOnTimeline(prices, timeline).every((p) => p.y === 20)).toBe(
      true,
    );
  });

  it('starts at now while retaining earlier samples for interpolation and the active price', () => {
    const start = new Date(2026, 10, 18).getTime();
    const now = start + 12.5 * hour + 123;
    const pv = [
      { x: start + 12 * hour, y: 2 },
      { x: start + 13 * hour, y: 4 },
      { x: start + 47 * hour, y: 1 },
    ];
    const prices = Array.from({ length: 96 }, (_, i) => ({
      x: start + (i * hour) / 4,
      y: i,
    }));
    const timeline = outlookTimeline(
      pv,
      [prices],
      outlookRange(pv, [prices], now, true, true),
      now,
    );
    expect(timeline[0]).toBe(now);
    expect(timeline.every((timestamp) => timestamp >= now)).toBe(true);
    expect(timeline.at(-1)).toBe(start + 47 * hour);
    expect(forecastOnTimeline(pv, timeline)[0].y).toBeCloseTo(3 + 246 / hour);
    const sampledPrices = pricesOnTimeline(prices, timeline);
    expect(sampledPrices[0].y).toBe(50);
    expect(sampledPrices.find((p) => p.x === start + 24 * hour)?.y).toBeNaN();
  });
});
