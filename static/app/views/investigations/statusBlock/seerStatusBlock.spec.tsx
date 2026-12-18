import {
  act,
  cleanup,
  render,
  screen,
  userEvent,
  within,
} from 'sentry-test/reactTestingLibrary';

import {
  InvestigationHypothesisFixture,
  InvestigationVerificationStepFixture,
  InvestigationWorkflowReportFixture,
} from 'sentry/views/investigations/fixtures';

import {getWorkflowStatusBlock} from './getSeerStatusBlock';
import {SeerStatusBlock} from './seerStatusBlock';

describe('SeerStatusBlock', () => {
  it('omits the elapsed time when there is nothing to count from', () => {
    render(<SeerStatusBlock variant="failed" title="Seer couldn't finish" />);

    expect(screen.queryByText(/\ds$/)).not.toBeInTheDocument();
  });

  it('renders an action only when one is supplied', () => {
    const {rerender} = render(
      <SeerStatusBlock variant="complete" title="Your investigation is ready" />
    );

    expect(screen.queryByTestId('seer-status-block-action')).not.toBeInTheDocument();

    rerender(
      <SeerStatusBlock
        variant="awaitingInput"
        title="Seer needs infrastructure metrics to continue"
        action={<button type="button">Connect Datadog</button>}
      />
    );

    expect(screen.getByTestId('seer-status-block-action')).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Connect Datadog'})).toBeInTheDocument();
  });

  it('starts closed, with the calls folded behind a line that counts them', async () => {
    render(
      <SeerStatusBlock
        variant="running"
        title="Seer is gathering context"
        toolActivity={[
          {id: 'a', kind: 'tool', status: 'completed', title: 'Query spans'},
          {id: 'b', kind: 'tool', status: 'failed', title: 'Fetch traces'},
          {id: 'c', kind: 'tool', status: 'queued', title: 'Group errors'},
          {id: 'd', kind: 'tool', status: 'running', title: 'Compare releases'},
        ]}
      />
    );

    const thinking = screen.getByTestId('seer-status-block-thinking');
    // Titled by the latest call, and closed even while the run works.
    const toggle = within(thinking).getByRole('button', {name: /Compare releases/});
    expect(toggle).toHaveAttribute('aria-expanded', 'false');

    await userEvent.click(toggle);
    const calls = within(thinking).getByRole('button', {name: '4 tool calls'});
    expect(calls).toHaveAttribute('aria-expanded', 'false');
    expect(screen.getByText('Query spans')).not.toBeVisible();

    await userEvent.click(calls);
    expect(
      within(thinking)
        .getAllByText(/^(Query spans|Fetch traces|Group errors|Compare releases)$/)
        .map(node => node.textContent)
    ).toEqual([
      'Compare releases',
      'Query spans',
      'Fetch traces',
      'Group errors',
      'Compare releases',
    ]);
    expect(within(thinking).getByRole('img', {name: 'Succeeded'})).toBeVisible();
    expect(within(thinking).getByRole('img', {name: 'Failed'})).toBeVisible();
    expect(within(thinking).getByRole('status', {name: 'Running'})).toBeVisible();
    // A queued call is waiting, not awaiting approval.
    expect(within(thinking).getByRole('status', {name: 'Waiting'})).toBeVisible();
    expect(screen.queryByLabelText('Waiting for approval')).not.toBeInTheDocument();
  });

  it("folds each run of calls between the agent's reasoning on its own", async () => {
    render(
      <SeerStatusBlock
        variant="running"
        title="Seer is gathering context"
        toolActivity={[
          {id: 'r1', kind: 'thought', text: 'Start with the error spans.'},
          {id: 'a', kind: 'api', status: 'completed', title: 'Query spans'},
          {id: 'b', kind: 'api', status: 'completed', title: 'Query traces'},
          {id: 'r2', kind: 'thought', text: 'The baseline looks backwards.'},
          {id: 'c', kind: 'api', status: 'completed', title: 'Compare releases'},
          {id: 'r3', kind: 'thought', text: 'Check the environment filter.'},
        ]}
      />
    );

    const thinking = screen.getByTestId('seer-status-block-thinking');
    // Reasoning came last, but the block is still titled by what the agent did.
    await userEvent.click(
      within(thinking).getByRole('button', {name: /Compare releases/})
    );

    const inOrder = [
      within(thinking).getByText('Start with the error spans.'),
      within(thinking).getByRole('button', {name: '2 tool calls'}),
      within(thinking).getByText('The baseline looks backwards.'),
      within(thinking).getByRole('button', {name: '1 tool call'}),
      within(thinking).getByText('Check the environment filter.'),
    ];
    inOrder
      .slice(1)
      .forEach((node, i) =>
        expect(inOrder[i]!.compareDocumentPosition(node)).toBe(
          Node.DOCUMENT_POSITION_FOLLOWING
        )
      );

    await userEvent.click(within(thinking).getByRole('button', {name: '2 tool calls'}));
    await userEvent.click(within(thinking).getByRole('button', {name: '1 tool call'}));
    // Reasoning is prose, not a call, so only the calls carry a status dot.
    expect(within(thinking).getAllByRole('img', {name: 'Succeeded'})).toHaveLength(3);
  });

  it('shows a thinking block before any call has landed', () => {
    render(<SeerStatusBlock variant="running" title="Seer is looking for causes" />);

    expect(
      within(screen.getByTestId('seer-status-block-thinking')).getByRole('button', {
        name: /Thinking/,
      })
    ).toBeInTheDocument();
  });

  describe('clock', () => {
    beforeEach(() => {
      jest.useFakeTimers();
      jest.setSystemTime(new Date('2030-01-01T00:00:00Z'));
    });

    afterEach(() => {
      try {
        cleanup();
        act(() => jest.runOnlyPendingTimers());
      } finally {
        jest.useRealTimers();
      }
    });

    it("counts up from the run's own start", () => {
      render(
        <SeerStatusBlock
          variant="running"
          title="Seer is gathering context"
          startTime={new Date('2029-12-31T23:59:18Z')}
        />
      );

      expect(screen.getByText('42.0s')).toBeInTheDocument();
      act(() => jest.advanceTimersByTime(1500));
      expect(screen.getByText('43.5s')).toBeInTheDocument();
    });

    it('counts from when the block appeared without one', () => {
      render(<SeerStatusBlock variant="running" title="Seer is gathering context" />);

      expect(screen.getByText('0.0s')).toBeInTheDocument();
      act(() => jest.advanceTimersByTime(1500));
      expect(screen.getByText('1.5s')).toBeInTheDocument();
    });
  });

  // A stopped run's last calls are history: a thinking block would read as
  // though the agent were still working.
  it('draws no thinking block once the run has stopped', () => {
    render(
      <SeerStatusBlock
        variant="failed"
        title="Seer couldn't finish this investigation"
        toolActivity={[
          {id: 'a', kind: 'tool', status: 'completed', title: 'Query spans'},
        ]}
      />
    );

    expect(screen.queryByTestId('seer-status-block-thinking')).not.toBeInTheDocument();
    expect(screen.queryByText('Query spans')).not.toBeInTheDocument();
  });
});

describe('getWorkflowStatusBlock', () => {
  it.each([
    ['awaiting_input', 'awaitingInput', 'Awaiting input'],
    ['failed', 'failed', 'Failed'],
    ['cancelled', 'cancelled', 'Cancelled'],
    ['succeeded', 'complete', 'Completed'],
  ] as const)(
    'maps the %s run status to the %s variant',
    (status, variant, statusLabel) => {
      expect(
        getWorkflowStatusBlock(InvestigationWorkflowReportFixture({status}))
      ).toMatchObject({variant, statusLabel});
    }
  );

  // Every in-flight phase shares one `running` status, so the phase is the
  // only thing that can tell them apart.
  it.each([
    ['broad_scan', 'Seer is gathering context', 'Running…'],
    ['reporting', 'Seer is bringing the findings together', 'Synthesizing…'],
    ['metadata', 'Seer is bringing the findings together', 'Synthesizing…'],
    ['workflow', 'Seer is investigating', 'Running…'],
  ] as const)('reads the %s phase as "%s"', (phase, title, statusLabel) => {
    expect(
      getWorkflowStatusBlock(
        InvestigationWorkflowReportFixture({status: 'running', phase})
      )
    ).toMatchObject({variant: 'running', title, statusLabel});
  });

  it('reads a run whose report is ready as complete', () => {
    expect(
      getWorkflowStatusBlock(
        InvestigationWorkflowReportFixture({
          status: 'running',
          phase: 'metadata',
          reportReady: true,
        })
      )
    ).toMatchObject({variant: 'complete', statusLabel: 'Completed'});
  });

  it('counts the hypotheses it is checking', () => {
    const block = getWorkflowStatusBlock(
      InvestigationWorkflowReportFixture({status: 'running', phase: 'investigating'})
    );

    expect(block.title).toBe('Seer found 3 possible causes and is checking for evidence');
  });

  it('does not quote a count before any hypothesis has landed', () => {
    const block = getWorkflowStatusBlock(
      InvestigationWorkflowReportFixture({
        status: 'running',
        phase: 'investigating',
        hypotheses: [],
      })
    );

    expect(block.title).toBe('Seer is checking for evidence');
  });

  // A check that broke still ran: the tally is how much work stands behind the
  // report, not how much of it succeeded.
  it('tallies checks that errored alongside those that produced a result', () => {
    expect(
      getWorkflowStatusBlock(
        InvestigationWorkflowReportFixture({
          hypotheses: [
            InvestigationHypothesisFixture({
              verificationSteps: [
                InvestigationVerificationStepFixture({id: 'a', result: 'Found it.'}),
                InvestigationVerificationStepFixture({
                  id: 'b',
                  result: null,
                  error: {code: 'timeout', message: 'Timed out.', retryable: true},
                }),
                InvestigationVerificationStepFixture({
                  id: 'c',
                  result: null,
                  error: null,
                }),
              ],
            }),
          ],
        })
      )
    ).toMatchObject({meta: '1 possible cause • 2 checks completed'});
  });

  it('describes a failed run with its error', () => {
    expect(
      getWorkflowStatusBlock(
        InvestigationWorkflowReportFixture({
          status: 'failed',
          error: 'The trace request timed out.',
        })
      )
    ).toMatchObject({description: 'The trace request timed out.'});
  });

  // The server's and the browser's clocks need not agree, so the run's start is
  // its elapsed time counted back from when the browser received the report.
  it("starts the clock at the run's start on the browser's clock", () => {
    expect(
      getWorkflowStatusBlock(
        InvestigationWorkflowReportFixture({
          status: 'running',
          phase: 'broad_scan',
          elapsedSeconds: 34.5,
        }),
        Date.parse('2030-01-01T00:00:00Z')
      )
    ).toMatchObject({startTime: new Date('2029-12-31T23:59:25.500Z')});
  });

  it('leaves the clock unanchored without a receipt time', () => {
    expect(
      getWorkflowStatusBlock(
        InvestigationWorkflowReportFixture({status: 'running', elapsedSeconds: 34.5})
      )
    ).toMatchObject({startTime: undefined});
  });

  // Once a run stops, its last calls are history: listing them would read as
  // though the agent were still working.
  it('passes the current tool calls along only while the run works', () => {
    const currentActivity = [
      {id: 'a', kind: 'tool', status: 'completed', title: 'Query spans'} as const,
    ];

    expect(
      getWorkflowStatusBlock(
        InvestigationWorkflowReportFixture({status: 'running', currentActivity})
      )
    ).toMatchObject({toolActivity: currentActivity});
    expect(
      getWorkflowStatusBlock(
        InvestigationWorkflowReportFixture({status: 'failed', currentActivity})
      )
    ).not.toHaveProperty('toolActivity');
  });
});
