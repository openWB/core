import { describe, expect, it } from 'vitest';
import { outlookRange } from './common-range';

const start = new Date(2026, 10, 18).getTime();
const hour = 3_600_000;
/** Create a unit-valued sample at an hour offset from the test window's start. */
const point = (hours: number) => ({ x: start + hours * hour, y: 1 });

describe('full PV forecast and electricity price period', () => {
  it('retains tomorrow’s PV forecast when prices end at midnight', () => {
    // Quarter-hour prices explicitly cover today, while PV includes tomorrow.
    const prices = Array.from({ length: 96 }, (_, i) => point(i / 4));
    expect(
      outlookRange([point(0), point(47)], [prices], start, true, true),
    ).toEqual({
      start,
      end: start + 47 * hour,
    });
  });

  it('retains prices beyond the last real forecast point', () => {
    expect(
      outlookRange(
        [point(0), point(12)],
        [[point(0), point(22), point(23)]],
        start,
        true,
        true,
      ),
    ).toEqual({ start, end: start + 24 * hour - 1 });
  });

  it('starts at now even when all available series begin later', () => {
    expect(
      outlookRange(
        [point(4), point(18)],
        [[point(2), point(19), point(20)]],
        start,
        true,
        true,
      ),
    ).toEqual({ start, end: start + 21 * hour - 1 });
    expect(
      outlookRange(
        [point(2), point(18)],
        [[point(4), point(19), point(20)]],
        start,
        true,
        true,
      ),
    ).toEqual({ start, end: start + 21 * hour - 1 });
  });

  it('uses the available series if the other configured module has no data', () => {
    expect(outlookRange([], [[point(0)]], start, true, true)).toEqual({
      start,
      end: start + 24 * hour - 1,
    });
    expect(outlookRange([point(0), point(12)], [], start, true, true)).toEqual({
      start,
      end: start + 12 * hour,
    });
    expect(outlookRange([], [[], []], start, true, true)).toBeNull();
  });

  it('includes disjoint or touching series without requiring an overlap', () => {
    expect(
      outlookRange(
        [point(0), point(4)],
        [[point(8), point(9)]],
        start,
        true,
        true,
      ),
    ).toEqual({ start, end: start + 10 * hour - 1 });
    expect(
      outlookRange(
        [point(0), point(8)],
        [[point(8), point(9)]],
        start,
        true,
        true,
      ),
    ).toEqual({ start, end: start + 10 * hour - 1 });
  });

  it('keeps the PV window inside today and tomorrow across DST changes', () => {
    const now = new Date(2026, 9, 25).getTime();
    const end = new Date(2026, 9, 27).getTime();
    expect(
      outlookRange(
        [
          { x: now - hour, y: 1 },
          { x: end + hour, y: 1 },
        ],
        [],
        now,
        true,
        true,
      ),
    ).toEqual({ start: now, end: end - 1 });
  });

  it('uses the full horizon of each tariff and fee series independently of total prices', () => {
    const total = [point(0), point(1)];
    const tariff = [point(29), point(30)];
    const fees = [point(-2), point(-1)];
    expect(
      outlookRange(
        [point(4), point(8)],
        [total, tariff, fees],
        start,
        true,
        true,
      ),
    ).toEqual({ start, end: start + 31 * hour - 1 });
    expect(outlookRange([], [[], tariff, []], start, true, true)).toEqual({
      start,
      end: start + 31 * hour - 1,
    });
  });

  it('does not constrain available prices to the two-day PV window', () => {
    expect(
      outlookRange(
        [point(0), point(12)],
        [[point(59), point(60)]],
        start,
        true,
        true,
      ),
    ).toEqual({ start, end: start + 61 * hour - 1 });
  });

  it('starts exactly at the current timestamp for each enabled module combination', () => {
    const now = start + 12 * hour + 34_567;
    const pv = [point(0), point(47)];
    const prices = [[point(0), point(22), point(23)]];
    expect(outlookRange(pv, prices, now, true, true)).toEqual({
      start: now,
      end: start + 47 * hour,
    });
    expect(outlookRange(pv, prices, now, true, false)).toEqual({
      start: now,
      end: start + 47 * hour,
    });
    expect(outlookRange(pv, prices, now, false, true)).toEqual({
      start: now,
      end: start + 24 * hour - 1,
    });
  });

  it('has no drawable outlook when all data ends at or before now', () => {
    const pv = [point(0), point(12)];
    const prices = [[point(10), point(11)]];
    expect(outlookRange(pv, prices, point(12).x, true, true)).toBeNull();
    expect(outlookRange(pv, prices, point(13).x, true, true)).toBeNull();
    expect(outlookRange([], prices, point(12).x - 1, false, true)).toBeNull();
  });
});

describe('period for individually configured modules', () => {
  const forecast = [point(0), point(47)];
  const prices = Array.from({ length: 96 }, (_, i) => point(i / 4));

  it('shows the full forecast without being limited by disabled price data', () => {
    expect(outlookRange(forecast, [], start, true, false)).toEqual({
      start,
      end: start + 47 * hour,
    });
    expect(outlookRange(forecast, [prices], start, true, false)).toEqual({
      start,
      end: start + 47 * hour,
    });
  });

  it('shows all price intervals independently of disabled forecast data', () => {
    expect(outlookRange([], [prices], start, false, true)).toEqual({
      start,
      end: start + 24 * hour - 1,
    });
    expect(
      outlookRange([point(8), point(12)], [prices], start, false, true),
    ).toEqual({
      start,
      end: start + 24 * hour - 1,
    });
  });

  it('shows the entire available range when both modules are configured', () => {
    expect(outlookRange(forecast, [prices], start, true, true)).toEqual({
      start,
      end: start + 47 * hour,
    });
    expect(outlookRange(forecast, [], start, true, true)).toEqual({
      start,
      end: start + 47 * hour,
    });
  });

  it('has no period when the selected module has no data or both are disabled', () => {
    expect(outlookRange([], [prices], start, true, false)).toBeNull();
    expect(outlookRange(forecast, [], start, false, true)).toBeNull();
    expect(outlookRange(forecast, [prices], start, false, false)).toBeNull();
  });
});
