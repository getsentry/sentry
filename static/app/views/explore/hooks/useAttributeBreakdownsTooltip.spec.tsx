import {act, fireEvent, renderHook} from 'sentry-test/reactTestingLibrary';

import {useAttributeBreakdownsTooltip} from './useAttributeBreakdownsTooltip';

const GRID = {left: 10, right: 200, top: 20, bottom: 150};

function makeChart(dom: HTMLElement) {
  return {
    getDom: () => dom,
    dispatchAction: jest.fn(),
    containPixel: jest.fn(
      (_finder: unknown, [x = -1, y = -1]: number[]) =>
        x >= GRID.left && x <= GRID.right && y >= GRID.top && y <= GRID.bottom
    ),
    convertToPixel: jest.fn().mockReturnValue(GRID.bottom),
  };
}

describe('useAttributeBreakdownsTooltip', () => {
  it('shows the tooltip just above the x axis line when the pointer moves over the x axis labels', () => {
    const dom = document.createElement('div');
    const chart = makeChart(dom);
    const chartRef = {current: {getEchartsInstance: () => chart}};
    renderHook(() =>
      useAttributeBreakdownsTooltip({chartRef, chartWidth: 400, formatter: () => ''})
    );

    fireEvent.mouseMove(dom, {clientX: 50, clientY: 170});

    expect(chart.dispatchAction).toHaveBeenCalledWith({type: 'showTip', x: 50, y: 149});
  });

  it('leaves the tooltip to ECharts when the pointer moves inside the grid', () => {
    const dom = document.createElement('div');
    const chart = makeChart(dom);
    const chartRef = {current: {getEchartsInstance: () => chart}};
    renderHook(() =>
      useAttributeBreakdownsTooltip({chartRef, chartWidth: 400, formatter: () => ''})
    );

    fireEvent.mouseMove(dom, {clientX: 50, clientY: 100});

    expect(chart.dispatchAction).not.toHaveBeenCalled();
  });

  it('freezes the tooltip just above the x axis line when an x axis label is clicked', () => {
    const dom = document.createElement('div');
    const chart = makeChart(dom);
    const chartRef = {current: {getEchartsInstance: () => chart}};
    renderHook(() =>
      useAttributeBreakdownsTooltip({chartRef, chartWidth: 400, formatter: () => ''})
    );

    act(() => {
      fireEvent.click(dom, {clientX: 50, clientY: 170});
    });

    expect(chart.dispatchAction).toHaveBeenCalledWith({type: 'showTip', x: 50, y: 149});
  });

  it('uses the current chart instance when the instance is replaced after mount', () => {
    const dom = document.createElement('div');
    const initialChart = makeChart(dom);
    const replacementChart = makeChart(dom);
    const chartRef = {current: {getEchartsInstance: () => initialChart}};
    renderHook(() =>
      useAttributeBreakdownsTooltip({chartRef, chartWidth: 400, formatter: () => ''})
    );

    chartRef.current = {getEchartsInstance: () => replacementChart};
    fireEvent.mouseMove(dom, {clientX: 50, clientY: 170});

    expect(initialChart.dispatchAction).not.toHaveBeenCalled();
    expect(replacementChart.dispatchAction).toHaveBeenCalledWith({
      type: 'showTip',
      x: 50,
      y: 149,
    });
  });
});
