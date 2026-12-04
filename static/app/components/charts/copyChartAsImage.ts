import type {ECharts} from 'echarts';
import * as echarts from 'echarts/core';
import {CanvasRenderer} from 'echarts/renderers';

echarts.use([CanvasRenderer]);

const PIXEL_RATIO = 2;
const PADDING = 16;
const TITLE_HEIGHT = 32;

interface ChartImageTitle {
  color: string;
  /**
   * CSS `font` shorthand, e.g. `500 14px Rubik, sans-serif`
   */
  font: string;
  text: string;
}

interface CopyChartAsImageOptions {
  backgroundColor: string;
  title?: ChartImageTitle;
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
 * created after the event, so the item is created right away and the image
 * fills it in once it's rendered.
 */
export function copyChartAsImage(
  chart: ECharts,
  options: CopyChartAsImageOptions
): Promise<void> {
  const item = new ClipboardItem({'image/png': renderChartImage(chart, options)});
  return navigator.clipboard.write([item]);
}

/**
 * Renders the chart's current option into a throwaway canvas-renderer chart.
 * Our charts use the SVG renderer, and drawing that SVG through an `<img>`
 * would lose the page's web fonts.
 */
async function renderChartImage(
  chart: ECharts,
  {backgroundColor, title}: CopyChartAsImageOptions
): Promise<Blob> {
  const width = chart.getWidth();
  const height = chart.getHeight();

  const offscreen = echarts.init(document.createElement('div'), null, {
    renderer: 'canvas',
    width,
    height,
    devicePixelRatio: PIXEL_RATIO,
  });

  let chartCanvas: HTMLCanvasElement;
  try {
    offscreen.setOption({...chart.getOption(), animation: false});
    chartCanvas = offscreen.renderToCanvas({backgroundColor, pixelRatio: PIXEL_RATIO});
  } finally {
    offscreen.dispose();
  }

  const headerHeight = title ? TITLE_HEIGHT : 0;
  const canvas = document.createElement('canvas');
  canvas.width = (width + PADDING * 2) * PIXEL_RATIO;
  canvas.height = (height + headerHeight + PADDING * 2) * PIXEL_RATIO;

  const context = canvas.getContext('2d');
  if (!context) {
    throw new Error('Could not get a 2D canvas context');
  }

  context.scale(PIXEL_RATIO, PIXEL_RATIO);
  context.fillStyle = backgroundColor;
  context.fillRect(0, 0, width + PADDING * 2, height + headerHeight + PADDING * 2);

  if (title) {
    context.font = title.font;
    context.fillStyle = title.color;
    context.textBaseline = 'middle';
    context.fillText(title.text, PADDING, PADDING + headerHeight / 2, width);
  }

  context.drawImage(chartCanvas, PADDING, PADDING + headerHeight, width, height);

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
