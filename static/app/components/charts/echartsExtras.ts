import {HeatmapChart, PieChart, ScatterChart, TreemapChart} from 'echarts/charts';
import {BrushComponent, DatasetComponent, VisualMapComponent} from 'echarts/components';
import {use as registerEcharts} from 'echarts/core';
import {CanvasRenderer} from 'echarts/renderers';

// Registered on demand by BaseChart, see `usesEchartsExtras`.
registerEcharts([
  BrushComponent,
  CanvasRenderer,
  DatasetComponent,
  HeatmapChart,
  PieChart,
  ScatterChart,
  TreemapChart,
  VisualMapComponent,
]);
