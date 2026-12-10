const hour = 3_600_000;

/** Return every local full-hour timestamp inside the inclusive chart range. */
export function outlookHourTicks(
  range: { start: number; end: number } | null,
): number[] {
  if (!range) return [];
  const first = new Date(range.start);
  first.setMinutes(0, 0, 0);
  let timestamp = first.getTime();
  while (timestamp < range.start) timestamp += hour;
  const ticks: number[] = [];
  for (; timestamp <= range.end; timestamp += hour) ticks.push(timestamp);
  return ticks;
}

/**
 * Choose a readable whole-hour label interval while keeping every hourly tick.
 * @param duration Displayed period in milliseconds.
 * @param width Available axis width in CSS pixels.
 * @param labelWidth Measured label width including horizontal spacing, in pixels.
 * @returns Number of hourly ticks between visible labels.
 */
export function outlookLabelStep(
  duration: number,
  width: number,
  labelWidth: number,
): number {
  const minimum = Math.max(
    1,
    Math.ceil((duration / hour) * (labelWidth / Math.max(width, labelWidth))),
  );
  return (
    [1, 2, 3, 4, 6, 8, 12, 24].find((step) => step >= minimum) ??
    Math.ceil(minimum / 24) * 24
  );
}
