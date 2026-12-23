import { describe, expect, it } from 'vitest';
import {
  currentPrice,
  nextPriceChange,
  priceIntervalEnd,
  pricePoints,
  steppedPrices,
} from './price-data';

describe('electricity price data', () => {
  it('converts EUR/Wh to ct/kWh, sorts timestamps, and retains zero and negative prices', () => {
    expect(
      pricePoints({
        '1800000900': '-0.00002',
        '1800000000': 0,
        '1800001800': 0.0003123,
      }),
    ).toEqual([
      { x: 1800000000000, y: 0 },
      { x: 1800000900000, y: -2 },
      { x: 1800001800000, y: 31.23 },
    ]);
    expect(
      pricePoints({
        invalid: 1,
        '1800000000': null,
        '1800000900': '',
        '1800001800': Infinity,
      }),
    ).toEqual([]);
    expect(pricePoints(undefined)).toEqual([]);
  });

  it('preserves fractional Unix seconds alongside integer and ISO timestamps in sorted order', () => {
    expect(
      pricePoints({
        '1800000001': 0.0004,
        '1800000000.125': 0.0001,
        [new Date(1800000000500).toISOString()]: 0.0002,
      }),
    ).toEqual([
      { x: 1800000000125, y: 10 },
      { x: 1800000000500, y: 20 },
      { x: 1800000001000, y: 40 },
    ]);
  });

  it('selects the active quarter-hour interval and rejects future or expired data', () => {
    const points = [
      { x: 0, y: 20 },
      { x: 900_000, y: 30 },
    ];
    expect(currentPrice(points, -1)).toBeNull();
    expect(currentPrice(points, 899_999)).toBe(20);
    expect(currentPrice(points, 900_000)).toBe(30);
    expect(currentPrice(points, 1799_999)).toBe(30);
    expect(currentPrice(points, 1800_000)).toBeNull();
    expect(currentPrice([], 0)).toBeNull();
  });

  it('infers a positive final interval when Unix and ISO keys describe the same time', () => {
    const start = new Date(2026, 11, 8, 12).getTime();
    const last = start + 3_600_000;
    const points = pricePoints({
      [start / 1000]: 0.0002,
      [last / 1000]: 0.0003,
      [new Date(last).toISOString()]: 0.0003,
    });
    const original = structuredClone(points);
    expect(priceIntervalEnd(points)).toBe(start + 7_200_000);
    expect(currentPrice(points, last + 1_800_000)).toBeCloseTo(30);
    expect(currentPrice(points, start + 7_200_000)).toBeNull();
    expect(steppedPrices(points).at(-1)?.x).toBe(start + 7_200_000 - 1);
    expect(points).toEqual(original);
  });

  it('uses local midnight when every price sample has the same timestamp', () => {
    const start = new Date(2026, 11, 8, 14, 30).getTime();
    const end = new Date(2026, 11, 9).getTime();
    const points = pricePoints({
      [start / 1000]: 0.0002,
      [new Date(start).toISOString()]: 0.0002,
    });
    expect(priceIntervalEnd(points)).toBe(end);
    expect(currentPrice(points, end - 1)).toBe(20);
    expect(currentPrice(points, end)).toBeNull();
  });

  it('extends the last step to its interval end and clips components to total-price availability', () => {
    const points = [
      { x: 0, y: 20 },
      { x: 3600_000, y: 30 },
      { x: 7200_000, y: 40 },
    ];
    expect(priceIntervalEnd(points)).toBe(10800_000);
    expect(steppedPrices(points).at(-1)).toEqual({ x: 10799_999, y: 40 });
    expect(steppedPrices(points, 5400_000)).toEqual([
      { x: 0, y: 20 },
      { x: 3600_000, y: 30 },
      { x: 5399_999, y: 30 },
    ]);
    expect(steppedPrices([], 5400_000)).toEqual([]);
    const start = new Date(2026, 10, 16, 23).getTime();
    const end = new Date(2026, 10, 17).getTime();
    expect(priceIntervalEnd([{ x: start, y: 10 }])).toBe(end);
  });

  it('finds the next price change: next interval start, then the series end, then none', () => {
    const points = [
      { x: 1800000000000, y: 30 },
      { x: 1800000900000, y: 32 },
    ];
    expect(nextPriceChange(points, 1799999999000)).toBe(1800000000000);
    expect(nextPriceChange(points, 1800000000000)).toBe(1800000900000);
    expect(nextPriceChange(points, 1800000899999)).toBe(1800000900000);
    expect(nextPriceChange(points, 1800000900000)).toBe(1800001800000);
    expect(nextPriceChange(points, 1800001800000)).toBeNull();
    expect(nextPriceChange([], 1800000000000)).toBeNull();
  });
});
