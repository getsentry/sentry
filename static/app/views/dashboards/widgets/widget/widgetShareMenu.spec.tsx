import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {toast} from '@sentry/scraps/toast';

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
jest.mock('echarts/core', () => ({use: () => {}, init: () => mockOffscreenChart}));

class MockClipboardItem {
  items: Record<string, Promise<Blob>>;
  constructor(items: Record<string, Promise<Blob>>) {
    this.items = items;
  }
}

function makeChartRef() {
  // Only what the copy reads: the on-page size doesn't matter
  const chart = {
    getOption: () => ({series: [{type: 'line', data: [1, 3, 2]}]}),
    isDisposed: () => false,
  };
  return {current: {getEchartsInstance: () => chart} as unknown as ReactEchartsRef};
}

describe('WidgetShareMenu', () => {
  afterEach(() => {
    jest.restoreAllMocks();
    // @ts-expect-error jsdom has no ClipboardItem; tests that need it define it
    delete window.ClipboardItem;
  });

  it('copies the chart to the clipboard as a PNG', async () => {
    window.ClipboardItem = MockClipboardItem as unknown as typeof ClipboardItem;
    const write = jest.fn().mockResolvedValue(undefined);
    Object.assign(navigator, {clipboard: {write}});
    const success = jest.spyOn(toast, 'success');

    render(<WidgetShareMenu chartRef={makeChartRef()} title="p95(span.duration)" />);

    await userEvent.click(screen.getByRole('button', {name: 'Share chart'}));
    await userEvent.click(screen.getByRole('menuitemradio', {name: 'Copy as image'}));

    await waitFor(() =>
      expect(success).toHaveBeenCalledWith('Copied chart to clipboard')
    );
    const [[item]] = write.mock.calls[0];
    const image = await item.items['image/png'];
    expect(image.type).toBe('image/png');
    // jest-canvas-mock encodes 4 bytes per pixel: 2400x1260 is 600x315 at 4x
    expect(image.size).toBe(2400 * 1260 * 4);
    expect(mockOffscreenChart.setOption).toHaveBeenCalledWith({
      series: [{type: 'line', data: [1, 3, 2]}],
      animation: false,
    });
    expect(mockOffscreenChart.dispose).toHaveBeenCalled();
  });

  it('shows an error when the clipboard rejects the image', async () => {
    window.ClipboardItem = MockClipboardItem as unknown as typeof ClipboardItem;
    Object.assign(navigator, {
      clipboard: {write: jest.fn().mockRejectedValue(new Error('Permission denied'))},
    });
    const error = jest.spyOn(toast, 'error');

    render(<WidgetShareMenu chartRef={makeChartRef()} />);

    await userEvent.click(screen.getByRole('button', {name: 'Share chart'}));
    await userEvent.click(screen.getByRole('menuitemradio', {name: 'Copy as image'}));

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
});
