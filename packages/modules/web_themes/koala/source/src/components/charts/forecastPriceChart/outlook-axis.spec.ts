import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { outlookHourTicks, outlookLabelStep } from './outlook-axis';

const hour = 3_600_000;

beforeEach(() => vi.stubEnv('TZ', 'Europe/Berlin'));
afterEach(() => vi.unstubAllEnvs());

describe('outlook hour ticks', () => {
  it('marks every full hour without moving the current-time chart boundary', () => {
    const start = new Date('2026-11-18T10:23:45.123+01:00').getTime();
    const end = new Date('2026-11-18T15:10:00+01:00').getTime();
    expect(outlookHourTicks({ start, end })).toEqual(
      [11, 12, 13, 14, 15].map((h) => new Date(2026, 10, 18, h).getTime()),
    );
    expect(outlookHourTicks({ start, end: start + 10 * 60_000 })).toEqual([]);
    expect(outlookHourTicks(null)).toEqual([]);
  });

  it('includes exact full-hour boundaries', () => {
    const start = new Date(2026, 10, 18, 10).getTime();
    expect(outlookHourTicks({ start, end: start + 2 * hour })).toEqual([
      start,
      start + hour,
      start + 2 * hour,
    ]);
  });

  it('skips the missing spring hour and preserves both repeated autumn hours', () => {
    expect(
      outlookHourTicks({
        start: Date.parse('2026-03-29T01:30:00+01:00'),
        end: Date.parse('2026-03-29T05:00:00+02:00'),
      }).map((time) => new Date(time).getHours()),
    ).toEqual([3, 4, 5]);
    const repeated = outlookHourTicks({
      start: Date.parse('2026-10-25T00:30:00+02:00'),
      end: Date.parse('2026-10-25T04:00:00+01:00'),
    });
    expect(repeated.map((time) => new Date(time).getHours())).toEqual([
      1, 2, 2, 3, 4,
    ]);
    expect(new Set(repeated).size).toBe(5);
    expect(
      outlookHourTicks({
        start: Date.parse('2026-10-25T02:30:00+01:00'),
        end: Date.parse('2026-10-25T03:00:00+01:00'),
      }),
    ).toEqual([Date.parse('2026-10-25T03:00:00+01:00')]);
  });
});

describe('outlook label spacing', () => {
  it('uses fewer labels for longer periods or narrower axes', () => {
    expect(outlookLabelStep(2 * hour, 1000, 80)).toBe(1);
    expect(outlookLabelStep(48 * hour, 1000, 80)).toBeGreaterThan(1);
    expect(outlookLabelStep(48 * hour, 240, 80)).toBeGreaterThan(
      outlookLabelStep(48 * hour, 1000, 80),
    );
  });

  it('reserves the measured label width plus spacing across outlook durations', () => {
    for (const hours of [2, 24, 48, 120]) {
      for (const width of [160, 360, 600, 1200]) {
        const step = outlookLabelStep(hours * hour, width, 80);
        expect(Number.isInteger(step)).toBe(true);
        expect(step).toBeGreaterThanOrEqual(1);
        expect((width * step) / hours).toBeGreaterThanOrEqual(80);
      }
    }
  });
});
