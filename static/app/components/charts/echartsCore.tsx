import ReactEchartsCore from 'echarts-for-react/lib/core';
import {BarChart, CustomChart, LineChart} from 'echarts/charts';
import {
  AriaComponent,
  AxisPointerComponent,
  DataZoomInsideComponent,
  GraphicComponent,
  GridComponent,
  LegendComponent,
  MarkAreaComponent,
  MarkLineComponent,
  MarkPointComponent,
  ToolboxComponent,
  TooltipComponent,
} from 'echarts/components';
import {
  connect,
  disconnect,
  dispose,
  getInstanceByDom,
  graphic,
  init,
  use as registerEcharts,
} from 'echarts/core';
import {LabelLayout, LegacyGridContainLabel} from 'echarts/features';
import {SVGRenderer} from 'echarts/renderers';

import {v5Theme} from './echartsV5Theme';

// Keep registrations explicit so importing a small API such as `connect` never
// pulls in ECharts' all-inclusive, side-effectful entry point. The legacy grid
// layout preserves the containLabel behavior from the previous full import.
// Anything that only a few charts need belongs in `echartsExtras`.
registerEcharts([
  AriaComponent,
  AxisPointerComponent,
  BarChart,
  CustomChart,
  DataZoomInsideComponent,
  GraphicComponent,
  GridComponent,
  LabelLayout,
  LegacyGridContainLabel,
  LegendComponent,
  LineChart,
  MarkAreaComponent,
  MarkLineComponent,
  MarkPointComponent,
  SVGRenderer,
  ToolboxComponent,
  TooltipComponent,
]);

export const echartsRuntime = {connect, disconnect, getInstanceByDom, graphic};

// echarts-for-react only calls these three. Passing the whole `echarts/core`
// namespace would keep every export of it in the bundle.
const ECHARTS = {dispose, getInstanceByDom, init};

type ReactEchartsCoreProps = React.ComponentProps<typeof ReactEchartsCore>;

interface EChartsCoreProps extends Omit<ReactEchartsCoreProps, 'echarts'> {
  ref?: React.Ref<ReactEchartsCore>;
}

export function EChartsCore({ref, theme, ...props}: EChartsCoreProps) {
  return (
    <ReactEchartsCore ref={ref} echarts={ECHARTS} theme={theme ?? v5Theme} {...props} />
  );
}
