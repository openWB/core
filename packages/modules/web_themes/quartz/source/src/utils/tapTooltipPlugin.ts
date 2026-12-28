import type { Chart, Plugin } from 'chart.js'

export const TOOLTIP_TOUCH_MS = 6000

const tooltipTimers = new WeakMap<Chart, ReturnType<typeof setTimeout>>()
const tooltipTouchListeners = new WeakMap<Chart, () => void>()

function hideTooltip(chart: Chart): void {
  clearTimeout(tooltipTimers.get(chart))
  chart.setActiveElements([])
  chart.tooltip?.setActiveElements([], { x: 0, y: 0 })
  chart.update('none')
}

/** Touch screens have no "leave": the tooltip a tap opened closes with the next touch (a tap then opens it anew) or after a few seconds. */
export const tapTooltipPlugin: Plugin<'line'> = {
  id: 'tapTooltip',
  afterInit(chart) {
    const onTouch = () => hideTooltip(chart)
    document.addEventListener('pointerdown', onTouch)
    tooltipTouchListeners.set(chart, onTouch)
  },
  afterEvent(chart, args) {
    if (args.event.type !== 'click') return
    clearTimeout(tooltipTimers.get(chart))
    tooltipTimers.set(chart, setTimeout(() => hideTooltip(chart), TOOLTIP_TOUCH_MS))
  },
  afterDestroy(chart) {
    clearTimeout(tooltipTimers.get(chart))
    const onTouch = tooltipTouchListeners.get(chart)
    if (onTouch) document.removeEventListener('pointerdown', onTouch)
  },
}
