import {act, cleanup, renderHook} from 'sentry-test/reactTestingLibrary';

import {formatElapsedDuration} from '@sentry/scraps/duration';

import {
  InvestigationAgenticDetailFixture,
  InvestigationDetailFixture,
  InvestigationOrchestrationFixture,
} from 'sentry/views/investigations/fixtures';
import {getSeerStatusBlock} from 'sentry/views/investigations/statusBlock/getSeerStatusBlock';
import type {
  InvestigationDetail,
  InvestigationOrchestration,
  WorkflowReport,
} from 'sentry/views/investigations/types';

import {useInvestigationRun, useRunSeconds} from './runTimer';

const timing = {
  startedAt: '2025-01-01T00:00:00Z',
  finishedAt: null,
  activeTimeElapsedSeconds: 24.5,
  activeSince: '2025-01-01T00:05:00Z',
  serverTime: '2025-01-01T00:05:10Z',
};

const agenticInvestigation = InvestigationAgenticDetailFixture();

function useShownRunTime({orchestration}: {orchestration: InvestigationOrchestration}) {
  const run = useInvestigationRun({
    investigation: agenticInvestigation,
    orchestration,
    orchestrationPending: false,
    workflowStatus: undefined,
  });
  const seconds = useRunSeconds(run?.timing);
  return seconds === null ? null : formatElapsedDuration(seconds * 1000);
}

function withWorkflow(report: WorkflowReport) {
  return InvestigationDetailFixture({workflowReport: report});
}

function useWorkflowSeconds({investigation}: {investigation: InvestigationDetail}) {
  const run = useInvestigationRun({
    investigation,
    orchestration: undefined,
    orchestrationPending: false,
    workflowStatus: undefined,
  });
  return useRunSeconds(run?.timing);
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

describe('useInvestigationRun', () => {
  it('returns null without a run', () => {
    const {result} = renderHook(() =>
      useInvestigationRun({
        investigation: InvestigationDetailFixture(),
        orchestration: undefined,
        orchestrationPending: false,
        workflowStatus: undefined,
      })
    );
    expect(result.current).toBeNull();
  });

  it('prefers the workflow report over the orchestration', () => {
    const {result} = renderHook(() =>
      useInvestigationRun({
        investigation: InvestigationAgenticDetailFixture({
          workflowReport: workflowReport({activeSeconds: 72, clockRunning: false}),
        }),
        orchestration: InvestigationOrchestrationFixture(timing),
        orchestrationPending: false,
        workflowStatus: {statusLabel: 'Complete', variant: 'complete'},
      })
    );
    expect(result.current).toEqual({
      status: {statusLabel: 'Complete', variant: 'complete'},
      timing: expect.objectContaining({seconds: 72, ticking: false}),
      isLoading: false,
    });
  });

  it("takes the orchestration's status without a workflow report", () => {
    const orchestration = InvestigationOrchestrationFixture(timing);
    const {result} = renderHook(() =>
      useInvestigationRun({
        investigation: agenticInvestigation,
        orchestration,
        orchestrationPending: false,
        workflowStatus: undefined,
      })
    );
    expect(result.current?.status).toEqual(getSeerStatusBlock(orchestration));
    expect(result.current?.isLoading).toBe(false);
  });

  it('loads while the orchestration request is pending', () => {
    const {result} = renderHook(() =>
      useInvestigationRun({
        investigation: agenticInvestigation,
        orchestration: undefined,
        orchestrationPending: true,
        workflowStatus: undefined,
      })
    );
    expect(result.current).toEqual({
      status: null,
      timing: expect.objectContaining({seconds: null}),
      isLoading: true,
    });
  });

  it('stops loading once the orchestration request settles without data', () => {
    const {result} = renderHook(() =>
      useInvestigationRun({
        investigation: agenticInvestigation,
        orchestration: undefined,
        orchestrationPending: false,
        workflowStatus: undefined,
      })
    );
    expect(result.current).toEqual({
      status: null,
      timing: expect.objectContaining({seconds: null}),
      isLoading: false,
    });
  });

  describe('with an orchestration', () => {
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

  describe('with a workflow report', () => {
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

    it('leaves the ticking to useRunSeconds, so its caller does not re-render', () => {
      const investigation = withWorkflow(
        workflowReport({activeSeconds: 10, clockRunning: true})
      );
      const renders = {count: 0};
      const {result} = renderHook(() => {
        renders.count++;
        return useInvestigationRun({
          investigation,
          orchestration: undefined,
          orchestrationPending: false,
          workflowStatus: undefined,
        });
      });
      expect(result.current?.timing).toEqual(
        expect.objectContaining({seconds: 10, ticking: true})
      );
      for (let i = 0; i < 20; i++) {
        act(() => jest.advanceTimersByTime(100));
      }
      expect(renders.count).toBe(1);
    });

    it('ticks while its clock runs and stops when it does not', () => {
      const {result, rerender} = renderHook(useWorkflowSeconds, {
        initialProps: {
          investigation: withWorkflow(
            workflowReport({activeSeconds: 10, clockRunning: true})
          ),
        },
      });
      expect(result.current).toBeCloseTo(10);
      act(() => jest.advanceTimersByTime(1000));
      expect(result.current).toBeCloseTo(11);

      rerender({
        investigation: withWorkflow(
          workflowReport({activeSeconds: 12, clockRunning: false})
        ),
      });
      expect(result.current).toBe(12);
      act(() => jest.advanceTimersByTime(5000));
      expect(result.current).toBe(12);
    });

    it('updates every tenth under a minute and every second after', () => {
      const {result} = renderHook(() =>
        useWorkflowSeconds({
          investigation: withWorkflow(
            workflowReport({activeSeconds: 59.5, clockRunning: true})
          ),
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
          investigation: withWorkflow(
            workflowReport({queued: true, elapsedSeconds: 3, activeSeconds: 0})
          ),
        })
      );
      expect(result.current).toBeCloseTo(3);
      act(() => jest.advanceTimersByTime(1000));
      expect(result.current).toBeCloseTo(4);
    });

    it('returns null while queued with no elapsed time yet', () => {
      const {result} = renderHook(() =>
        useWorkflowSeconds({
          investigation: withWorkflow(
            workflowReport({queued: true, elapsedSeconds: null})
          ),
        })
      );
      expect(result.current).toBeNull();
      act(() => jest.advanceTimersByTime(1000));
      expect(result.current).toBeNull();
    });
  });
});
