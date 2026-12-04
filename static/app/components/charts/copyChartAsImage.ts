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
const CHART_WIDTH = IMAGE_WIDTH - PADDING * 2;
const CHART_HEIGHT = IMAGE_HEIGHT - TITLE_HEIGHT - PADDING * 2;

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
 * Renders the chart's current option into a throwaway canvas-renderer chart
 * at the fixed image size.
 * Our charts use the SVG renderer, and drawing that SVG through an `<img>`
 * would lose the page's web fonts.
 */
async function renderChartImage(
  chart: ECharts,
  {backgroundColor, title}: CopyChartAsImageOptions
): Promise<Blob> {
  const offscreen = echarts.init(document.createElement('div'), null, {
    renderer: 'canvas',
    width: CHART_WIDTH,
    height: CHART_HEIGHT,
    devicePixelRatio: PIXEL_RATIO,
  });

  let chartCanvas: HTMLCanvasElement;
  try {
    // Large series, such as heat maps, draw in chunks across frames, so wait
    // until every chunk is drawn
    const finished = new Promise<void>(resolve => offscreen.on('finished', resolve));
    offscreen.setOption({...chart.getOption(), animation: false});
    await finished;
    chartCanvas = offscreen.renderToCanvas({backgroundColor, pixelRatio: PIXEL_RATIO});
  } finally {
    offscreen.dispose();
  }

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

  if (title) {
    context.font = title.font;
    context.fillStyle = title.color;
    context.textBaseline = 'middle';
    context.fillText(title.text, PADDING, PADDING + TITLE_HEIGHT / 2, CHART_WIDTH);
  }

  context.drawImage(
    chartCanvas,
    PADDING,
    PADDING + TITLE_HEIGHT,
    CHART_WIDTH,
    CHART_HEIGHT
  );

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
