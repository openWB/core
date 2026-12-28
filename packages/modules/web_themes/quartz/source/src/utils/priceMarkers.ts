import type { AnnotationOptions } from 'chartjs-plugin-annotation'
import { getCssColor, hexToRgba } from '@/utils/color'
import { formatMaxDecimals } from '@/utils/format'

/** Dashed horizontal lines for the optional lower (green) and upper (red) price marker. The labels sit away from each other and on a panel background, so the price curve does not make them unreadable. */
export function priceMarkerAnnotations(markers: { lower?: number; upper?: number }): AnnotationOptions[] {
  const line = (value: number, color: string, below: boolean): AnnotationOptions => ({
    type: 'line',
    scaleID: 'y',
    value,
    borderColor: color,
    borderWidth: 1.5,
    borderDash: [6, 4],
    label: {
      display: true,
      content: `${formatMaxDecimals(value, 1)} ct`,
      position: 'end',
      backgroundColor: hexToRgba(getCssColor('--panel'), 0.85),
      color,
      font: { size: 11, weight: 'normal' },
      yAdjust: below ? 10 : -10,
      padding: { x: 4, y: 1 },
    },
  })
  const annotations: AnnotationOptions[] = []
  if (markers.lower !== undefined) annotations.push(line(markers.lower, getCssColor('--pv'), false))
  if (markers.upper !== undefined) annotations.push(line(markers.upper, getCssColor('--error'), true))
  return annotations
}
