import 'echarts/theme/v5.js';

import type {ECharts} from 'echarts';
import * as echarts from 'echarts/core';
import {CanvasRenderer} from 'echarts/renderers';

echarts.use([CanvasRenderer]);

// Every copied image has the same size, whatever size the chart has on the
// page, so images line up when they're pasted next to each other. Slack and
// GitHub show images inline at roughly 400-600px wide, so the chart is laid
// out at 600x315 and drawn at 4x (2400x1260 pixels): its 11-12px axis text
// stays readable inline and sharp when the image is opened full size.
const IMAGE_WIDTH = 600;
const IMAGE_HEIGHT = 315;
const PIXEL_RATIO = 4;
const PADDING = 16;
const TITLE_HEIGHT = 32;
const CONTENT_WIDTH = IMAGE_WIDTH - PADDING * 2;

const LEGEND_ROW_HEIGHT = 20;
const LEGEND_MAX_ROWS = 2;
const LEGEND_BOTTOM_GAP = 4;
const LEGEND_ITEM_GAP = 12;
const LEGEND_SWATCH_SIZE = 8;
const LEGEND_SWATCH_GAP = 6;
// Same cap as the legend on the page
const LEGEND_MAX_LABEL_WIDTH = 180;

// Large series draw in chunks across frames. If the last chunk never draws,
// give up instead of leaving the copy pending forever.
const DRAW_TIMEOUT_MS = 10_000;

interface ChartImageText {
  color: string;
  /**
   * CSS `font` shorthand, e.g. `500 14px Rubik, sans-serif`
   */
  font: string;
}

interface ChartImageTitle extends ChartImageText {
  text: string;
}

interface ChartImageLegendItem {
  color: string;
  label: string;
  suffix?: string;
}

interface ChartImageLegend extends ChartImageText {
  items: ChartImageLegendItem[];
  /**
   * Color of each item's suffix
   */
  secondaryColor: string;
}

interface CopyChartAsImageOptions {
  backgroundColor: string;
  legend?: ChartImageLegend;
  title?: ChartImageTitle;
}

// Charts that draw their legend outside the canvas register its items here,
// so the copied image can draw them too
const chartImageLegends = new WeakMap<ECharts, ChartImageLegendItem[]>();

export function setChartImageLegend(chart: ECharts, items: ChartImageLegendItem[]) {
  chartImageLegends.set(chart, items);
}

export function getChartImageLegend(chart: ECharts): ChartImageLegendItem[] {
  return chartImageLegends.get(chart) ?? [];
}

export function canCopyChartAsImage(): boolean {
  return (
    typeof ClipboardItem !== 'undefined' &&
    typeof navigator.clipboard?.write === 'function'
  );
}

/**
 * Copies a PNG of the chart to the clipboard. Call it directly from a user
 * event handler: Safari rejects clipboard writes whose `ClipboardItem` is
 * created after the event. An async function runs synchronously up to its
 * first `await`, so the item is created and written right away, and the
 * image fills it in once it's rendered.
 */
export async function copyChartAsImage(
  chart: ECharts,
  options: CopyChartAsImageOptions
): Promise<void> {
  const image = renderChartImage(chart, options);
  // When the clipboard rejects before it reads the image, nothing else
  // handles the image's own rejection
  image.catch(() => {});
  const item = new ClipboardItem({'image/png': image});
  await navigator.clipboard.write([item]);
}

/**
 * Renders the chart's current option into a throwaway canvas-renderer chart
 * at the fixed image size, whatever renderer and size the chart on the page
 * uses. Drawing an SVG-rendered chart through an `<img>` would lose the
 * page's web fonts.
 */
async function renderChartImage(
  chart: ECharts,
  {backgroundColor, legend, title}: CopyChartAsImageOptions
): Promise<Blob> {
  const canvas = document.createElement('canvas');
  canvas.width = IMAGE_WIDTH * PIXEL_RATIO;
  canvas.height = IMAGE_HEIGHT * PIXEL_RATIO;

  const context = canvas.getContext('2d');
  if (!context) {
    throw new Error('Could not get a 2D canvas context');
  }

  context.scale(PIXEL_RATIO, PIXEL_RATIO);
  context.fillStyle = backgroundColor;
  context.fillRect(0, 0, IMAGE_WIDTH, IMAGE_HEIGHT);
  context.textBaseline = 'middle';

  if (title) {
    context.font = title.font;
    context.fillStyle = title.color;
    context.fillText(
      truncateText(context, title.text, CONTENT_WIDTH),
      PADDING,
      PADDING + TITLE_HEIGHT / 2
    );
  }

  let legendHeight = 0;
  if (legend && legend.items.length > 0) {
    const rows = drawLegend(context, legend, PADDING + TITLE_HEIGHT);
    legendHeight = rows * LEGEND_ROW_HEIGHT + LEGEND_BOTTOM_GAP;
  }

  const chartTop = PADDING + TITLE_HEIGHT + legendHeight;
  const chartHeight = IMAGE_HEIGHT - chartTop - PADDING;
  const chartCanvas = await renderChartCanvas(chart, backgroundColor, chartHeight);
  context.drawImage(chartCanvas, PADDING, chartTop, CONTENT_WIDTH, chartHeight);

  return await new Promise<Blob>((resolve, reject) => {
    canvas.toBlob(blob => {
      if (blob) {
        resolve(blob);
      } else {
        reject(new Error('Could not encode the chart as a PNG'));
      }
    }, 'image/png');
  });
}

async function renderChartCanvas(
  chart: ECharts,
  backgroundColor: string,
  height: number
): Promise<HTMLCanvasElement> {
  // `BaseChart` draws with the v5 theme, so the copy must too, or anything
  // the option leaves to the theme falls back to the v6 defaults
  const offscreen = echarts.init(document.createElement('div'), 'v5', {
    renderer: 'canvas',
    width: CONTENT_WIDTH,
    height,
    devicePixelRatio: PIXEL_RATIO,
  });

  let timeout: number | undefined;
  try {
    // Large series, such as heat maps, draw in chunks across frames, so wait
    // until every chunk is drawn
    await new Promise<void>((resolve, reject) => {
      timeout = window.setTimeout(
        () => reject(new Error('Timed out drawing the chart')),
        DRAW_TIMEOUT_MS
      );
      offscreen.on('finished', () => resolve());
      offscreen.setOption({...chart.getOption(), animation: false});
    });
    return offscreen.renderToCanvas({backgroundColor, pixelRatio: PIXEL_RATIO});
  } finally {
    window.clearTimeout(timeout);
    offscreen.dispose();
  }
}

interface PlacedLegendItem {
  item: ChartImageLegendItem;
  label: string;
  labelWidth: number;
  width: number;
  x: number;
}

/**
 * Draws the legend as rows of swatches and labels starting at `top`, and
 * returns how many rows it used. Items that don't fit in the rows are
 * summarized as "+N more", like the legend on the page.
 */
function drawLegend(
  context: CanvasRenderingContext2D,
  legend: ChartImageLegend,
  top: number
): number {
  context.font = legend.font;

  let lastRow: PlacedLegendItem[] = [];
  const rows = [lastRow];
  let x = 0;
  let placedCount = 0;
  for (const item of legend.items) {
    const label = truncateText(context, item.label, LEGEND_MAX_LABEL_WIDTH);
    const labelWidth = context.measureText(label).width;
    const suffixWidth = item.suffix ? context.measureText(` · ${item.suffix}`).width : 0;
    const width = LEGEND_SWATCH_SIZE + LEGEND_SWATCH_GAP + labelWidth + suffixWidth;

    if (x > 0 && x + width > CONTENT_WIDTH) {
      if (rows.length === LEGEND_MAX_ROWS) {
        break;
      }
      lastRow = [];
      rows.push(lastRow);
      x = 0;
    }
    lastRow.push({item, label, labelWidth, width, x});
    x += width + LEGEND_ITEM_GAP;
    placedCount++;
  }

  const lastRowEnd = () => {
    const last = lastRow.at(-1);
    return last ? last.x + last.width + LEGEND_ITEM_GAP : 0;
  };
  let hiddenCount = legend.items.length - placedCount;
  let moreText = '';
  if (hiddenCount > 0) {
    // Make room for the summary at the end of the last row
    moreText = `+${hiddenCount} more`;
    while (
      lastRow.length > 1 &&
      lastRowEnd() + context.measureText(moreText).width > CONTENT_WIDTH
    ) {
      lastRow.pop();
      hiddenCount++;
      moreText = `+${hiddenCount} more`;
    }
  }

  rows.forEach((row, rowIndex) => {
    const centerY = top + rowIndex * LEGEND_ROW_HEIGHT + LEGEND_ROW_HEIGHT / 2;
    for (const {item, label, labelWidth, x: itemX} of row) {
      const left = PADDING + itemX;
      context.fillStyle = item.color;
      context.beginPath();
      context.roundRect(
        left,
        centerY - LEGEND_SWATCH_SIZE / 2,
        LEGEND_SWATCH_SIZE,
        LEGEND_SWATCH_SIZE,
        2
      );
      context.fill();

      const labelLeft = left + LEGEND_SWATCH_SIZE + LEGEND_SWATCH_GAP;
      context.fillStyle = legend.color;
      context.fillText(label, labelLeft, centerY);
      if (item.suffix) {
        context.fillStyle = legend.secondaryColor;
        context.fillText(` · ${item.suffix}`, labelLeft + labelWidth, centerY);
      }
    }
  });

  if (moreText) {
    context.fillStyle = legend.secondaryColor;
    context.fillText(
      moreText,
      PADDING + lastRowEnd(),
      top + (rows.length - 0.5) * LEGEND_ROW_HEIGHT
    );
  }

  return rows.length;
}

/**
 * Shortens `text` with an ellipsis to fit `maxWidth` in the context's current
 * font. `fillText`'s own `maxWidth` squashes the glyphs instead.
 */
function truncateText(
  context: CanvasRenderingContext2D,
  text: string,
  maxWidth: number
): string {
  if (context.measureText(text).width <= maxWidth) {
    return text;
  }
  let end = text.length;
  while (end > 0 && context.measureText(`${text.slice(0, end)}…`).width > maxWidth) {
    end--;
  }
  return `${text.slice(0, end).trimEnd()}…`;
}
