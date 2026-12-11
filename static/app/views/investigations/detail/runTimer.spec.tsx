import {act, cleanup, renderHook} from 'sentry-test/reactTestingLibrary';

import {formatElapsedDuration} from '@sentry/scraps/duration';

import {InvestigationOrchestrationFixture} from 'sentry/views/investigations/fixtures';
import type {
  InvestigationOrchestration,
  WorkflowReport,
} from 'sentry/views/investigations/types';

import {useRunElapsedSeconds} from './runTimer';

const timing = {
  startedAt: '2025-01-01T00:00:00Z',
  finishedAt: null,
  activeTimeElapsedSeconds: 24.5,
  activeSince: '2025-01-01T00:05:00Z',
  serverTime: '2025-01-01T00:05:10Z',
};

function useShownRunTime({orchestration}: {orchestration: InvestigationOrchestration}) {
  const {seconds} = useRunElapsedSeconds({orchestration});
  return seconds === null ? null : formatElapsedDuration(seconds * 1000);
}

describe('useRunElapsedSeconds with an orchestration', () => {
  beforeEach(() => {
    jest.useFakeTimers();
    jest.setSystemTime(new Date('2030-01-01T00:00:00Z'));
  });

  afterEach(() => {
    jest.useRealTimers();
  });

  it('ticks from accumulated work plus the server interval despite clock skew or changes', () => {
    const {result} = renderHook(useShownRunTime, {
      initialProps: {orchestration: InvestigationOrchestrationFixture(timing)},
    });
    expect(result.current).toBe('34.5s');
    act(() => jest.advanceTimersByTime(700));
    expect(result.current).toBe('35.2s');
    jest.setSystemTime(new Date('2020-01-01T00:00:00Z'));
    act(() => jest.advanceTimersByTime(300));
    expect(result.current).toBe('35.5s');
  });

  it('reanchors to fresh API data and preserves the duration after remounting', () => {
    const {result, rerender, unmount} = renderHook(useShownRunTime, {
      initialProps: {orchestration: InvestigationOrchestrationFixture(timing)},
    });
    act(() => jest.advanceTimersByTime(1000));
    const refreshed = InvestigationOrchestrationFixture({
      ...timing,
      serverTime: '2025-01-01T00:05:12Z',
    });
    rerender({orchestration: refreshed});
    expect(result.current).toBe('36.5s');
    unmount();
    const remounted = renderHook(useShownRunTime, {
      initialProps: {orchestration: refreshed},
    });
    expect(remounted.result.current).toBe('36.5s');
    act(() => jest.advanceTimersByTime(500));
    expect(remounted.result.current).toBe('37.0s');
  });

  it('freezes throughout input waits and resumes without counting the wait', () => {
    const {result, rerender} = renderHook(useShownRunTime, {
      initialProps: {orchestration: InvestigationOrchestrationFixture(timing)},
    });
    act(() => jest.advanceTimersByTime(1000));
    rerender({
      orchestration: InvestigationOrchestrationFixture({
        ...timing,
        status: 'awaiting_input',
        activeSince: null,
        activeTimeElapsedSeconds: 35.5,
        serverTime: '2025-01-01T00:05:11Z',
      }),
    });
    act(() => jest.advanceTimersByTime(60_000));
    expect(result.current).toBe('35.5s');
    rerender({
      orchestration: InvestigationOrchestrationFixture({
        ...timing,
        activeTimeElapsedSeconds: 35.5,
        activeSince: '2025-01-01T00:06:11Z',
        serverTime: '2025-01-01T00:06:11Z',
      }),
    });
    expect(result.current).toBe('35.5s');
    act(() => jest.advanceTimersByTime(500));
    expect(result.current).toBe('36.0s');
  });

  it.each(['completed', 'failed', 'cancelled'] as const)(
    'freezes on %s and resumes on retry',
    status => {
      const stopped = InvestigationOrchestrationFixture({
        ...timing,
        status,
        activeSince: null,
        activeTimeElapsedSeconds: 72,
        finishedAt: '2025-01-01T00:06:00Z',
      });
      const {result, rerender} = renderHook(useShownRunTime, {
        initialProps: {orchestration: stopped},
      });
      act(() => jest.advanceTimersByTime(60_000));
      expect(result.current).toBe('1m 12s');
      rerender({
        orchestration: InvestigationOrchestrationFixture({
          ...timing,
          generation: stopped.generation + 1,
          activeTimeElapsedSeconds: 72,
          activeSince: '2025-01-01T00:07:00Z',
          serverTime: '2025-01-01T00:07:00Z',
        }),
      });
      act(() => jest.advanceTimersByTime(1000));
      expect(result.current).toBe('1m 13s');
    }
  );

  it('stays frozen while Seer only refreshes the next step', () => {
    const completed = InvestigationOrchestrationFixture();
    const {result} = renderHook(useShownRunTime, {
      initialProps: {
        orchestration: InvestigationOrchestrationFixture({
          ...timing,
          status: 'processing',
          phase: 'metadata',
          activeSince: null,
          activeTimeElapsedSeconds: 72,
          finishedAt: '2025-01-01T00:06:00Z',
          report: {...completed.report, status: 'completed'},
        }),
      },
    });
    act(() => jest.advanceTimersByTime(60_000));
    expect(result.current).toBe('1m 12s');
  });

  it('stops while Seer writes the first next step', () => {
    const completed = InvestigationOrchestrationFixture();
    const {result} = renderHook(useShownRunTime, {
      initialProps: {
        orchestration: InvestigationOrchestrationFixture({
          ...timing,
          status: 'processing',
          phase: 'metadata',
          report: {...completed.report, status: 'completed'},
        }),
      },
    });
    expect(result.current).toBe('34.5s');
    act(() => jest.advanceTimersByTime(60_000));
    expect(result.current).toBe('34.5s');
  });

  it('keeps the settled time while the next step polls', () => {
    const completed = InvestigationOrchestrationFixture();
    const writingNextStep = (serverTime: string) =>
      InvestigationOrchestrationFixture({
        ...timing,
        serverTime,
        status: 'processing',
        phase: 'metadata',
        report: {...completed.report, status: 'completed'},
      });
    const {result, rerender} = renderHook(useShownRunTime, {
      initialProps: {orchestration: writingNextStep(timing.serverTime)},
    });
    expect(result.current).toBe('34.5s');

    rerender({
      orchestration: writingNextStep(
        new Date(Date.parse(timing.serverTime) + 4_000).toISOString()
      ),
    });
    expect(result.current).toBe('34.5s');

    rerender({
      orchestration: InvestigationOrchestrationFixture({
        ...timing,
        status: 'completed',
        finishedAt: '2025-01-01T00:05:20Z',
        activeSince: null,
        activeTimeElapsedSeconds: 44.5,
      }),
    });
    expect(result.current).toBe('34.5s');
  });

  it.each([
    {},
    {...timing, startedAt: null},
    {...timing, activeTimeElapsedSeconds: undefined},
    {...timing, activeTimeElapsedSeconds: -1},
    {...timing, activeTimeElapsedSeconds: Number.NaN},
    {...timing, activeSince: undefined},
    {...timing, serverTime: undefined},
    {...timing, serverTime: 'bad'},
    {...timing, activeSince: '2025-01-01T00:06:00Z'},
    {...timing, status: 'completed', finishedAt: null},
    {...timing, status: 'awaiting_input'},
    {...timing, finishedAt: '2025-01-01T00:06:00Z'},
  ])('omits unreliable timing: %j', overrides => {
    const {result} = renderHook(useShownRunTime, {
      initialProps: {orchestration: InvestigationOrchestrationFixture(overrides)},
    });
    expect(result.current).toBeNull();
  });
});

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

describe('useRunElapsedSeconds', () => {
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

  it('ticks while an orchestration is active', () => {
    const {result} = renderHook(() =>
      useRunElapsedSeconds({orchestration: InvestigationOrchestrationFixture(timing)})
    );
    expect(result.current.ticking).toBe(true);
    expect(result.current.seconds).toBeCloseTo(34.5);
    act(() => jest.advanceTimersByTime(1000));
    expect(result.current.seconds).toBeCloseTo(35.5);
  });

  it('holds still once the orchestration settles', () => {
    const {result} = renderHook(() =>
      useRunElapsedSeconds({
        orchestration: InvestigationOrchestrationFixture({
          ...timing,
          status: 'completed',
          activeSince: null,
          activeTimeElapsedSeconds: 72,
          finishedAt: '2025-01-01T00:06:00Z',
        }),
      })
    );
    expect(result.current).toEqual({seconds: 72, ticking: false});
    act(() => jest.advanceTimersByTime(60_000));
    expect(result.current).toEqual({seconds: 72, ticking: false});
  });

  it('ticks a workflow report while its clock runs and stops when it does not', () => {
    const {result, rerender} = renderHook(
      ({report}: {report: WorkflowReport}) => useRunElapsedSeconds({report}),
      {initialProps: {report: workflowReport({activeSeconds: 10, clockRunning: true})}}
    );
    expect(result.current.ticking).toBe(true);
    act(() => jest.advanceTimersByTime(1000));
    expect(result.current.seconds).toBeCloseTo(11);

    rerender({report: workflowReport({activeSeconds: 12, clockRunning: false})});
    expect(result.current).toEqual({seconds: 12, ticking: false});
    act(() => jest.advanceTimersByTime(5000));
    expect(result.current).toEqual({seconds: 12, ticking: false});
  });

  it('updates every tenth under a minute and every second after', () => {
    const {result} = renderHook(() =>
      useRunElapsedSeconds({
        report: workflowReport({activeSeconds: 59.5, clockRunning: true}),
      })
    );
    act(() => jest.advanceTimersByTime(400));
    expect(result.current.seconds).toBeCloseTo(59.9);
    act(() => jest.advanceTimersByTime(100));
    expect(result.current.seconds).toBeCloseTo(60);
    act(() => jest.advanceTimersByTime(900));
    expect(result.current.seconds).toBeCloseTo(60);
    act(() => jest.advanceTimersByTime(100));
    expect(result.current.seconds).toBeCloseTo(61);
  });

  it('counts elapsed time while a workflow report is queued', () => {
    const {result} = renderHook(() =>
      useRunElapsedSeconds({
        report: workflowReport({queued: true, elapsedSeconds: 3, activeSeconds: 0}),
      })
    );
    expect(result.current.ticking).toBe(true);
    expect(result.current.seconds).toBeCloseTo(3);
  });

  it.each([
    {name: 'no run', source: {}},
    {
      name: 'unreliable orchestration timing',
      source: {
        orchestration: InvestigationOrchestrationFixture({...timing, startedAt: null}),
      },
    },
    {
      name: 'a queued report with no elapsed time yet',
      source: {report: workflowReport({queued: true, elapsedSeconds: null})},
    },
  ])('returns null seconds for $name', ({source}) => {
    const {result} = renderHook(() => useRunElapsedSeconds(source));
    expect(result.current).toEqual({seconds: null, ticking: false});
    act(() => jest.advanceTimersByTime(1000));
    expect(result.current).toEqual({seconds: null, ticking: false});
  });

  it('formats as the timer does', () => {
    const {result} = renderHook(() =>
      useRunElapsedSeconds({orchestration: InvestigationOrchestrationFixture(timing)})
    );
    expect(formatElapsedDuration(result.current.seconds! * 1000)).toBe('34.5s');
    act(() => jest.advanceTimersByTime(60_000));
    expect(formatElapsedDuration(result.current.seconds! * 1000)).toBe('1m 34s');
  });
});
