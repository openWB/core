import {
  Chart,
  Tooltip,
  Legend,
  LineController,
  LineElement,
  PointElement,
  LinearScale,
  TimeScale,
  Filler,
  type ChartType,
  type TooltipPositionerFunction,
} from 'chart.js'
import annotationPlugin from 'chartjs-plugin-annotation'
import 'chartjs-adapter-luxon'

Chart.register(Tooltip, Legend, LineController, LineElement, PointElement, LinearScale, TimeScale, Filler, annotationPlugin)

declare module 'chart.js' {
  interface TooltipPositionerMap {
    besideCursor: TooltipPositionerFunction<ChartType>
  }
}

// the default position (average of the points) puts a long tooltip on top of the cursor; place it next to the cursor, on the side with more room
Tooltip.positioners.besideCursor = function (items, eventPosition) {
  const { x, y } = eventPosition
  if (x === null || y === null) return Tooltip.positioners.average.call(this, items, eventPosition)
  return {
    x,
    y,
    xAlign: x <= this.chart.width / 2 ? 'left' : 'right',
    yAlign: 'center',
  }
}
