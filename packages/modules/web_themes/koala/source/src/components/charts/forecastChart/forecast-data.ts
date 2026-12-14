export interface ForecastPoint {
  x: number;
  y: number;
}

/**
 * Return today's and tomorrow's local calendar-day boundaries, respecting DST.
 * @param now Unix timestamp in milliseconds.
 * @returns Inclusive start and exclusive end in Unix milliseconds.
 */
export function forecastRange(now: number): { start: number; end: number } {
  const start = new Date(now);
  start.setHours(0, 0, 0, 0);
  const end = new Date(start);
  end.setDate(end.getDate() + 2);
  return { start: start.getTime(), end: end.getTime() };
}

/**
 * Parse valid, nonnegative PV samples for today and tomorrow into sorted points.
 * @param values Timestamp-keyed power in watts, using Unix seconds (including fractions) or ISO dates.
 * @param now Unix timestamp in milliseconds used to select the local days.
 * @returns Points with Unix milliseconds and power in kW.
 */
export function forecastPoints(values: unknown, now: number): ForecastPoint[] {
  if (!values || typeof values !== 'object' || Array.isArray(values)) return [];
  const { start, end } = forecastRange(now);
  return Object.entries(values)
    .flatMap(([timestamp, power]) => {
      // Accept Unix seconds with optional fractions as well as ISO timestamps.
      const x = /^\d+(\.\d+)?$/.test(timestamp)
        ? Number(timestamp) * 1000
        : Date.parse(timestamp);
      const y = forecastNumber(power);
      return Number.isFinite(x) && x >= start && x < end && y !== null && y >= 0
        ? [{ x, y: y / 1000 }]
        : [];
    })
    .sort((a, b) => a.x - b.x);
}

/** Return a finite number from numeric MQTT values, or null for invalid input. */
export function forecastNumber(value: unknown): number | null {
  if (typeof value !== 'number' && typeof value !== 'string') return null;
  if (typeof value === 'string' && !value.trim()) return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}
