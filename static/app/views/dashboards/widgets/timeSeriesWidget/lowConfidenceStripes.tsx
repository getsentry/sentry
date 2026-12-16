/**
 * Low confidence data is hatched with thin diagonal lines. Canvas patterns are
 * anchored to the chart's origin, so neighbouring hatched shapes line up
 * without any offsets.
 */
const LINE_WIDTH = 1;
const LINE_GAP = 5;
const LINE_ROTATION = Math.PI / 4;

/**
 * Hatch lines for low confidence data, as an ECharts decal
 */
export function hatchLinesDecal(lineColor: string) {
  return {
    symbol: 'rect' as const,
    symbolSize: 1,
    dashArrayX: [1, 0],
    dashArrayY: [LINE_WIDTH, LINE_GAP],
    rotation: LINE_ROTATION,
    color: lineColor,
  };
}
