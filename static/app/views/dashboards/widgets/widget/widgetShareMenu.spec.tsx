import type {ECharts} from 'echarts';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {toast} from '@sentry/scraps/toast';

import {setChartImageLegend} from 'sentry/components/charts/copyChartAsImage';
import type {ReactEchartsRef} from 'sentry/types/echarts';

import {WidgetShareMenu} from './widgetShareMenu';

// Jest stubs out ECharts, so the offscreen canvas chart is faked too. It
// finishes drawing as soon as it gets an option.
let mockFinishedHandler: (() => void) | undefined;
const mockOffscreenChart = {
  on: jest.fn((event: string, handler: () => void) => {
    if (event === 'finished') {
      mockFinishedHandler = handler;
    }
  }),
  setOption: jest.fn(() => mockFinishedHandler?.()),
  renderToCanvas: jest.fn(() => document.createElement('canvas')),
  dispose: jest.fn(),
};
const mockInit = jest.fn((..._args: unknown[]) => mockOffscreenChart);
jest.mock('echarts/core', () => ({
  use: () => {},
  init: (...args: unknown[]) => mockInit(...args),
}));

class MockClipboardItem {
  items: Record<string, Promise<Blob>>;
  constructor(items: Record<string, Promise<Blob>>) {
    this.items = items;
  }
}

function makeChart({isDisposed = false} = {}) {
  // Only what the copy reads: the on-page size doesn't matter
  return {
    getOption: () => ({series: [{type: 'line', data: [1, 3, 2]}]}),
    isDisposed: () => isDisposed,
  } as unknown as ECharts;
}

function makeChartRef(chart = makeChart()) {
  return {current: {getEchartsInstance: () => chart} as unknown as ReactEchartsRef};
}

function mockClipboard(write = jest.fn().mockResolvedValue(undefined)) {
  window.ClipboardItem = MockClipboardItem as unknown as typeof ClipboardItem;
  Object.assign(navigator, {clipboard: {write}});
  return write;
}

async function copyAsImage() {
  await userEvent.click(screen.getByRole('button', {name: 'Share chart'}));
  await userEvent.click(screen.getByRole('menuitemradio', {name: 'Copy as image'}));
}

describe('WidgetShareMenu', () => {
  afterEach(() => {
    jest.restoreAllMocks();
    jest.clearAllMocks();
    mockFinishedHandler = undefined;
    // @ts-expect-error jsdom has no ClipboardItem; tests that need it define it
    delete window.ClipboardItem;
  });

  it('copies the chart to the clipboard as a PNG', async () => {
    const write = mockClipboard();
    const success = jest.spyOn(toast, 'success');

    render(<WidgetShareMenu chartRef={makeChartRef()} title="p95(span.duration)" />);
    await copyAsImage();

    await waitFor(() =>
      expect(success).toHaveBeenCalledWith('Copied chart to clipboard')
    );
    const [[item]] = write.mock.calls[0];
    const image = await item.items['image/png'];
    expect(image.type).toBe('image/png');
    // jest-canvas-mock encodes 4 bytes per pixel: 2400x1260 is 600x315 at 4x
    expect(image.size).toBe(2400 * 1260 * 4);
    expect(mockInit).toHaveBeenCalledWith(
      expect.any(HTMLDivElement),
      'v5',
      expect.objectContaining({renderer: 'canvas'})
    );
    expect(mockOffscreenChart.setOption).toHaveBeenCalledWith({
      series: [{type: 'line', data: [1, 3, 2]}],
      animation: false,
    });
    expect(mockOffscreenChart.dispose).toHaveBeenCalled();
  });

  it('draws the legend that the chart registered', async () => {
    mockClipboard();
    const fillText = jest.spyOn(CanvasRenderingContext2D.prototype, 'fillText');
    const success = jest.spyOn(toast, 'success');
    const chart = makeChart();
    setChartImageLegend(chart, [
      {label: 'p50(span.duration)', color: '#7553FF'},
      {label: 'p95(span.duration)', suffix: 'Release', color: '#FF0000'},
    ]);

    render(<WidgetShareMenu chartRef={makeChartRef(chart)} />);
    await copyAsImage();

    await waitFor(() =>
      expect(success).toHaveBeenCalledWith('Copied chart to clipboard')
    );
    const drawnText = fillText.mock.calls.map(([text]) => text);
    expect(drawnText).toEqual(
      expect.arrayContaining(['p50(span.duration)', 'p95(span.duration)', ' · Release'])
    );
  });

  it('truncates a long title instead of squashing it', async () => {
    mockClipboard();
    const fillText = jest.spyOn(CanvasRenderingContext2D.prototype, 'fillText');
    const success = jest.spyOn(toast, 'success');
    const title = 'count(span.duration), '.repeat(40);

    render(<WidgetShareMenu chartRef={makeChartRef()} title={title} />);
    await copyAsImage();

    await waitFor(() =>
      expect(success).toHaveBeenCalledWith('Copied chart to clipboard')
    );
    const [titleCall] = fillText.mock.calls;
    expect(titleCall).toHaveLength(3);
    expect(titleCall![0]).toMatch(/…$/);
    expect(titleCall![0].length).toBeLessThan(title.length);
  });

  it('shows an error when the clipboard rejects the image', async () => {
    mockClipboard(jest.fn().mockRejectedValue(new Error('Permission denied')));
    const error = jest.spyOn(toast, 'error');

    render(<WidgetShareMenu chartRef={makeChartRef()} />);
    await copyAsImage();

    await waitFor(() => expect(error).toHaveBeenCalledWith('Could not copy the chart'));
  });

  it('shows an error when the browser rejects the clipboard item', async () => {
    mockClipboard();
    window.ClipboardItem = jest.fn(() => {
      throw new TypeError('Unsupported item');
    }) as unknown as typeof ClipboardItem;
    const error = jest.spyOn(toast, 'error');

    render(<WidgetShareMenu chartRef={makeChartRef()} />);
    await copyAsImage();

    await waitFor(() => expect(error).toHaveBeenCalledWith('Could not copy the chart'));
  });

  it('shows an error when the image cannot be encoded', async () => {
    // Like the browser, the clipboard waits for the image before it resolves
    mockClipboard(
      jest.fn(([item]: MockClipboardItem[]) => item!.items['image/png']!.then(() => {}))
    );
    jest
      .spyOn(HTMLCanvasElement.prototype, 'toBlob')
      .mockImplementation(callback => callback(null));
    const error = jest.spyOn(toast, 'error');

    render(<WidgetShareMenu chartRef={makeChartRef()} />);
    await copyAsImage();

    await waitFor(() => expect(error).toHaveBeenCalledWith('Could not copy the chart'));
  });

  it('disables copying when the browser cannot write images to the clipboard', async () => {
    render(<WidgetShareMenu chartRef={makeChartRef()} />);

    await userEvent.click(screen.getByRole('button', {name: 'Share chart'}));

    expect(screen.getByRole('menuitemradio', {name: 'Copy as image'})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
  });

  it.each([
    ['has not rendered', {current: null}],
    ['was disposed', makeChartRef(makeChart({isDisposed: true}))],
  ])('disables copying when the chart %s', async (_, chartRef) => {
    mockClipboard();

    render(<WidgetShareMenu chartRef={chartRef} />);

    await userEvent.click(screen.getByRole('button', {name: 'Share chart'}));

    expect(screen.getByRole('menuitemradio', {name: 'Copy as image'})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
  });
});
