export interface PricePoint {
  x: number;
  y: number;
}

/**
 * Parse MQTT prices into timestamp-sorted chart points, discarding invalid entries.
 * @param values Timestamp-keyed prices in EUR/Wh, using Unix seconds (including fractions) or ISO dates.
 * @returns Points with Unix milliseconds and prices in ct/kWh.
 */
export function pricePoints(values: unknown): PricePoint[] {
  if (!values || typeof values !== 'object' || Array.isArray(values)) return [];
  return Object.entries(values)
    .flatMap(([timestamp, value]) => {
      const x = /^\d+(\.\d+)?$/.test(timestamp)
        ? Number(timestamp) * 1000
        : Date.parse(timestamp);
      if (
        !Number.isFinite(x) ||
        (typeof value !== 'number' && typeof value !== 'string') ||
        (typeof value === 'string' && !value.trim())
      )
        return [];
      // MQTT publishes EUR/Wh; the status page displays ct/kWh.
      const y = Number(value) * 100_000;
      return Number.isFinite(y) ? [{ x, y }] : [];
    })
    .sort((a, b) => a.x - b.x);
}

/**
 * Infer the final end from distinct sorted timestamps, or local midnight for one time.
 * @returns Exclusive end in Unix milliseconds, or null for an empty series.
 */
export function priceIntervalEnd(points: PricePoint[]): number | null {
  const last = points.at(-1);
  if (!last) return null;
  const previous = points.findLast((point) => point.x < last.x);
  if (previous) return last.x + (last.x - previous.x);
  // With only one distinct time, its duration is unknown: use the local day end,
  // matching the status page instead of extending it indefinitely.
  const end = new Date(last.x);
  end.setHours(24, 0, 0, 0);
  return end.getTime();
}

/**
 * Read the price valid at a timestamp without extending the final interval.
 * @param points Timestamp-sorted prices in ct/kWh.
 * @param now Unix timestamp in milliseconds.
 * @returns The interval price, or null outside the available period.
 */
export function currentPrice(points: PricePoint[], now: number): number | null {
  const end = priceIntervalEnd(points);
  if (end === null || now >= end) return null;
  return points.findLast((point) => point.x <= now)?.y ?? null;
}

/**
 * Find when the price valid at a timestamp changes: the next interval start or the end of the series.
 * @param points Timestamp-sorted prices.
 * @param now Unix timestamp in milliseconds.
 * @returns Unix milliseconds, or null when no change follows.
 */
export function nextPriceChange(
  points: PricePoint[],
  now: number,
): number | null {
  const next = points.find((point) => point.x > now);
  if (next) return next.x;
  const end = priceIntervalEnd(points);
  return end !== null && end > now ? end : null;
}

/**
 * Extend the last step to just before its interval end without mutating the input.
 * @param points Timestamp-sorted prices.
 * @param limit Optional exclusive cutoff in Unix milliseconds.
 */
export function steppedPrices(
  points: PricePoint[],
  limit?: number,
): PricePoint[] {
  const filtered =
    limit === undefined ? points : points.filter((p) => p.x < limit);
  const end = priceIntervalEnd(filtered);
  if (end === null) return [];
  const last = filtered[filtered.length - 1];
  return [...filtered, { x: Math.min(end, limit ?? end) - 1, y: last.y }];
}
