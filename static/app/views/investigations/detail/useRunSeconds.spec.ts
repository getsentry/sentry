import {act, cleanup, renderHook} from 'sentry-test/reactTestingLibrary';

import type {WorkflowReport} from 'sentry/views/investigations/types';

import {getWorkflowTiming, useRunSeconds} from './useRunSeconds';

function useWorkflowSeconds({report}: {report: WorkflowReport}) {
  return useRunSeconds(getWorkflowTiming(report));
}

function workflowReport(overrides: Partial<WorkflowReport>): WorkflowReport {
  return {
    active: false,
    activity: [],
    hypotheses: [],
    hypothesisBlockKeys: [],
    runId: 'run-1',
    summary: null,
    ...overrides,
  };
}

describe('useRunSeconds', () => {
  beforeEach(() => {
    jest.useFakeTimers();
  });

  afterEach(() => {
    try {
      cleanup();
      act(() => {
        jest.runOnlyPendingTimers();
      });
    } finally {
      jest.useRealTimers();
    }
  });

  it('ticks while its clock runs and stops when it does not', () => {
    const {result, rerender} = renderHook(useWorkflowSeconds, {
      initialProps: {report: workflowReport({activeSeconds: 10, clockRunning: true})},
    });
    expect(result.current).toBeCloseTo(10);
    act(() => jest.advanceTimersByTime(1000));
    expect(result.current).toBeCloseTo(11);

    rerender({report: workflowReport({activeSeconds: 12, clockRunning: false})});
    expect(result.current).toBe(12);
    act(() => jest.advanceTimersByTime(5000));
    expect(result.current).toBe(12);
  });

  it('updates every tenth under a minute and every second after', () => {
    const {result} = renderHook(() =>
      useWorkflowSeconds({
        report: workflowReport({activeSeconds: 59.5, clockRunning: true}),
      })
    );
    act(() => jest.advanceTimersByTime(400));
    expect(result.current).toBeCloseTo(59.9);
    act(() => jest.advanceTimersByTime(100));
    expect(result.current).toBeCloseTo(60);
    act(() => jest.advanceTimersByTime(900));
    expect(result.current).toBeCloseTo(60);
    act(() => jest.advanceTimersByTime(100));
    expect(result.current).toBeCloseTo(61);
  });

  it('counts elapsed time while queued', () => {
    const {result} = renderHook(() =>
      useWorkflowSeconds({
        report: workflowReport({queued: true, elapsedSeconds: 3, activeSeconds: 0}),
      })
    );
    expect(result.current).toBeCloseTo(3);
    act(() => jest.advanceTimersByTime(1000));
    expect(result.current).toBeCloseTo(4);
  });

  it('returns null while queued with no elapsed time yet', () => {
    const {result} = renderHook(() =>
      useWorkflowSeconds({report: workflowReport({queued: true, elapsedSeconds: null})})
    );
    expect(result.current).toBeNull();
    act(() => jest.advanceTimersByTime(1000));
    expect(result.current).toBeNull();
  });
});
