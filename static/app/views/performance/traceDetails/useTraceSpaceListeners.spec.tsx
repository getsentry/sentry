import {ThemeFixture} from 'sentry-fixture/theme';

import {renderHook} from 'sentry-test/reactTestingLibrary';

import {TraceScheduler} from './traceRenderers/traceScheduler';
import {TraceView} from './traceRenderers/traceView';
import {VirtualizedViewManager} from './traceRenderers/virtualizedViewManager';
import {useTraceSpaceListeners} from './useTraceSpaceListeners';

describe('useTraceSpaceListeners', () => {
  function setup() {
    const traceScheduler = new TraceScheduler();
    const view = new TraceView();
    const viewManager = new VirtualizedViewManager(
      {list: {width: 0.5}, span_list: {width: 0.5}},
      traceScheduler,
      view,
      ThemeFixture()
    );
    const syncQueryParam = jest
      .spyOn(viewManager, 'enqueueFOVQueryParamSync')
      .mockImplementation(() => {});
    renderHook(() => useTraceSpaceListeners({traceScheduler, view, viewManager}));

    traceScheduler.dispatch('initialize trace space', [1000, 0, 1000, 1]);
    traceScheduler.dispatch('set trace view', {x: 200, width: 100});
    syncQueryParam.mockClear();
    return {traceScheduler, view, syncQueryParam};
  }

  it('keeps the zoom and updates the URL when the space of the trace changes', () => {
    const {traceScheduler, view, syncQueryParam} = setup();

    traceScheduler.dispatch('set trace space', [500, 0, 2000, 1]);

    expect(view.trace_view.serialize()).toEqual([700, 0, 100, 1]);
    expect(syncQueryParam).toHaveBeenCalledTimes(1);
  });

  it('resets the zoom when a trace is initialized', () => {
    const {traceScheduler, view} = setup();

    traceScheduler.dispatch('initialize trace space', [500, 0, 2000, 1]);

    expect(view.trace_view.serialize()).toEqual([0, 0, 2000, 1]);
  });
});
