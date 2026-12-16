const LINE_WIDTH = 1;
const LINE_GAP = 5;
const LINE_ROTATION = Math.PI / 4;

/**
 * Hatch lines for a low confidence mark, drawn over its fill, or for empty
 * space, drawn under the data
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
