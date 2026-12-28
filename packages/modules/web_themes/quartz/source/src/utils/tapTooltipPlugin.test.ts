// @vitest-environment happy-dom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Chart } from 'chart.js'
import { TOOLTIP_TOUCH_MS, tapTooltipPlugin } from './tapTooltipPlugin'

function fakeChart() {
  return {
    setActiveElements: vi.fn(),
    update: vi.fn(),
    tooltip: { setActiveElements: vi.fn() },
  } as unknown as Chart<'line'> & {
    setActiveElements: ReturnType<typeof vi.fn>
    tooltip: { setActiveElements: ReturnType<typeof vi.fn> }
  }
}

const options = {}
const noArgs = {} as never
const clickEvent = { event: { type: 'click' } } as never
const hoverEvent = { event: { type: 'mousemove' } } as never

describe('tapTooltipPlugin', () => {
  beforeEach(() => vi.useFakeTimers())
  afterEach(() => vi.useRealTimers())

  it('hides the tooltip a few seconds after a tap', () => {
    const chart = fakeChart()
    tapTooltipPlugin.afterEvent?.(chart, clickEvent, options)

    vi.advanceTimersByTime(TOOLTIP_TOUCH_MS - 1)
    expect(chart.setActiveElements).not.toHaveBeenCalled()
    vi.advanceTimersByTime(1)
    expect(chart.setActiveElements).toHaveBeenCalledWith([])
    expect(chart.tooltip.setActiveElements).toHaveBeenCalled()
  })

  it('ignores events other than a tap', () => {
    const chart = fakeChart()
    tapTooltipPlugin.afterEvent?.(chart, hoverEvent, options)

    vi.advanceTimersByTime(2 * TOOLTIP_TOUCH_MS)
    expect(chart.setActiveElements).not.toHaveBeenCalled()
  })

  it('restarts the countdown with every tap', () => {
    const chart = fakeChart()
    tapTooltipPlugin.afterEvent?.(chart, clickEvent, options)
    vi.advanceTimersByTime(TOOLTIP_TOUCH_MS - 1000)
    tapTooltipPlugin.afterEvent?.(chart, clickEvent, options)
    vi.advanceTimersByTime(TOOLTIP_TOUCH_MS - 1000)

    expect(chart.setActiveElements).not.toHaveBeenCalled()
  })

  it('hides the tooltip at the next touch anywhere on the page', () => {
    const chart = fakeChart()
    tapTooltipPlugin.afterInit?.(chart, noArgs, options)

    document.dispatchEvent(new Event('pointerdown'))
    expect(chart.setActiveElements).toHaveBeenCalledWith([])

    tapTooltipPlugin.afterDestroy?.(chart, noArgs, options)
  })

  it('stops listening and drops its timer when the chart is destroyed', () => {
    const chart = fakeChart()
    tapTooltipPlugin.afterInit?.(chart, noArgs, options)
    tapTooltipPlugin.afterEvent?.(chart, clickEvent, options)
    tapTooltipPlugin.afterDestroy?.(chart, noArgs, options)

    document.dispatchEvent(new Event('pointerdown'))
    vi.advanceTimersByTime(2 * TOOLTIP_TOUCH_MS)
    expect(chart.setActiveElements).not.toHaveBeenCalled()
  })
})
