import {QueryClientProvider} from '@tanstack/react-query';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {makeTestQueryClient} from 'sentry-test/queryClient';
import {
  act,
  cleanup,
  render,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';

import {InvestigationOrchestrationFixture} from 'sentry/views/investigations/fixtures';

import {
  InvestigationHypotheses,
  shouldPollInvestigationRun,
} from './investigationHypotheses';

const organization = OrganizationFixture({features: ['investigations']});
const orchestrationUrl =
  '/organizations/org-slug/investigations/investigation-1/orchestration/';

function renderHypotheses(
  props: Partial<React.ComponentProps<typeof InvestigationHypotheses>> = {}
) {
  const queryClient = makeTestQueryClient();
  const result = render(
    <InvestigationHypotheses investigationId="investigation-1" {...props} />,
    {
      additionalWrapper: ({children}) => (
        <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
      ),
      organization,
    }
  );
  return {...result, queryClient};
}

describe('shouldPollInvestigationRun', () => {
  it.each([
    ['pending', true],
    ['processing', true],
    [undefined, true],
    // Blocked on a person, not on the agent. Every investigation created
    // without a prompt starts here, so polling would never stop.
    ['awaiting_input', false],
    ['completed', false],
    ['failed', false],
    ['cancelled', false],
  ] as const)('%s polls: %s', (status, expected) => {
    expect(shouldPollInvestigationRun(status)).toBe(expected);
  });
});

describe('InvestigationHypotheses', () => {
  it('renders the hypotheses carried on the projection', async () => {
    MockApiClient.addMockResponse({
      url: orchestrationUrl,
      body: InvestigationOrchestrationFixture({phase: 'investigating'}),
    });

    renderHypotheses();

    expect(await screen.findAllByTestId('investigation-hypothesis')).toHaveLength(3);
  });

  it('tallies the verdicts in the panel header', async () => {
    MockApiClient.addMockResponse({
      url: orchestrationUrl,
      body: InvestigationOrchestrationFixture({phase: 'completed', status: 'completed'}),
    });

    renderHypotheses({phase: 'completed', status: 'completed'});

    const toggle = await screen.findByRole('button', {name: /Hypotheses/});
    expect(toggle).toHaveAccessibleName(
      'Hypotheses 1 supported • 1 inconclusive • 1 refuted'
    );
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
  });

  it('keeps the panel collapsed across refetches once the viewer closes it', async () => {
    MockApiClient.addMockResponse({
      url: orchestrationUrl,
      body: InvestigationOrchestrationFixture({phase: 'investigating'}),
    });
    const {queryClient} = renderHypotheses();

    await screen.findAllByTestId('investigation-hypothesis');
    const toggle = screen.getByRole('button', {name: /Hypotheses/});
    expect(toggle).toHaveAttribute('aria-expanded', 'true');

    await userEvent.click(toggle);
    await act(() => queryClient.invalidateQueries());
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(screen.getByTestId('investigation-hypotheses')).not.toBeVisible();
  });

  it('stays open when verification finishes while the viewer is on the page', async () => {
    MockApiClient.addMockResponse({
      url: orchestrationUrl,
      body: InvestigationOrchestrationFixture({phase: 'investigating'}),
    });
    const {queryClient} = renderHypotheses({phase: 'investigating'});
    await screen.findAllByTestId('investigation-hypothesis');
    const toggle = screen.getByRole('button', {name: /Hypotheses/});
    expect(toggle).toHaveAttribute('aria-expanded', 'true');

    for (const phase of ['reporting', 'metadata'] as const) {
      const reporting = MockApiClient.addMockResponse({
        url: orchestrationUrl,
        body: InvestigationOrchestrationFixture({phase}),
      });
      await act(() => queryClient.invalidateQueries());
      await waitFor(() => expect(reporting).toHaveBeenCalled());
      expect(toggle).toHaveAttribute('aria-expanded', 'true');
    }

    const completed = MockApiClient.addMockResponse({
      url: orchestrationUrl,
      body: InvestigationOrchestrationFixture({phase: 'completed', status: 'completed'}),
    });
    await act(() => queryClient.invalidateQueries());
    await waitFor(() => expect(completed).toHaveBeenCalled());
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByTestId('investigation-hypotheses')).toBeVisible();
  });

  it('starts collapsed when a completed run loads without a summary phase', async () => {
    MockApiClient.addMockResponse({
      url: orchestrationUrl,
      body: InvestigationOrchestrationFixture({phase: 'completed', status: 'completed'}),
    });
    renderHypotheses();
    await screen.findAllByTestId('investigation-hypothesis');

    const toggle = screen.getByRole('button', {name: /Hypotheses/});
    expect(toggle).toHaveAttribute('aria-expanded', 'false');

    await userEvent.click(toggle);
    expect(screen.getByTestId('investigation-hypotheses')).toBeVisible();
  });

  it.each(['reporting', 'metadata', 'completed'] as const)(
    'starts collapsed when loading a run already in %s',
    async phase => {
      MockApiClient.addMockResponse({
        url: orchestrationUrl,
        body: InvestigationOrchestrationFixture({phase}),
      });
      renderHypotheses({phase});
      await screen.findAllByTestId('investigation-hypothesis');

      expect(screen.getByRole('button', {name: /Hypotheses/})).toHaveAttribute(
        'aria-expanded',
        'false'
      );
      expect(screen.getByTestId('investigation-hypotheses')).not.toBeVisible();
    }
  );

  it.each(['failed', 'cancelled'] as const)(
    'keeps the panel open when verification is interrupted: %s',
    async status => {
      MockApiClient.addMockResponse({
        url: orchestrationUrl,
        body: InvestigationOrchestrationFixture({phase: status, status}),
      });
      renderHypotheses();

      expect(await screen.findByRole('button', {name: /Hypotheses/})).toHaveAttribute(
        'aria-expanded',
        'true'
      );
    }
  );

  it('highlights the report primary hypothesis', async () => {
    MockApiClient.addMockResponse({
      url: orchestrationUrl,
      body: InvestigationOrchestrationFixture(),
    });

    renderHypotheses();

    const cards = await screen.findAllByTestId('investigation-hypothesis');
    expect(cards[0]).toHaveAttribute('data-primary', 'true');
    expect(cards[1]).toHaveAttribute('data-primary', 'false');
  });

  it('renders nothing when the projection carries no hypotheses', async () => {
    const request = MockApiClient.addMockResponse({
      url: orchestrationUrl,
      body: InvestigationOrchestrationFixture({hypotheses: []}),
    });

    renderHypotheses();

    await waitFor(() => expect(request).toHaveBeenCalled());
    expect(screen.queryByTestId('investigation-hypotheses')).not.toBeInTheDocument();
  });

  describe('with fake timers', () => {
    beforeEach(() => {
      jest.useFakeTimers();
    });
    afterEach(async () => {
      try {
        cleanup();
        await act(() => jest.runOnlyPendingTimersAsync());
      } finally {
        jest.useRealTimers();
      }
    });

    it('does not poll a run that has no Seer run', async () => {
      const request = MockApiClient.addMockResponse({
        url: orchestrationUrl,
        body: InvestigationOrchestrationFixture({runId: null, status: 'pending'}),
      });
      renderHypotheses();
      await waitFor(() => expect(request).toHaveBeenCalledTimes(1));

      await act(() => jest.advanceTimersByTimeAsync(10_000));

      expect(request).toHaveBeenCalledTimes(1);
    });
  });

  it('does not fetch when there is no agentic run behind the investigation', () => {
    const request = MockApiClient.addMockResponse({
      url: orchestrationUrl,
      body: InvestigationOrchestrationFixture(),
    });

    render(
      <InvestigationHypotheses investigationId="investigation-1" enabled={false} />,
      {
        additionalWrapper: ({children}) => (
          <QueryClientProvider client={makeTestQueryClient()}>
            {children}
          </QueryClientProvider>
        ),
        organization,
      }
    );

    expect(request).not.toHaveBeenCalled();
  });

  it('asks Seer about a hypothesis from its menu', async () => {
    MockApiClient.addMockResponse({
      url: orchestrationUrl,
      body: InvestigationOrchestrationFixture(),
    });
    const onAskSeer = jest.fn();

    renderHypotheses({onAskSeer});
    await screen.findAllByTestId('investigation-hypothesis');
    await userEvent.click(screen.getByRole('button', {name: /Hypotheses/}));
    await userEvent.click(
      await screen.findByRole('button', {
        name: 'Actions for An external SSO provider slowed the response',
      })
    );
    await userEvent.click(await screen.findByRole('menuitemradio', {name: 'Ask Seer'}));

    expect(onAskSeer).toHaveBeenCalledTimes(1);
    expect(onAskSeer).toHaveBeenCalledWith(expect.objectContaining({id: 'hypothesis-2'}));
  });

  it('asks Seer about every hypothesis from the panel menu', async () => {
    MockApiClient.addMockResponse({
      url: orchestrationUrl,
      body: InvestigationOrchestrationFixture(),
    });
    const onAskSeerAboutHypotheses = jest.fn();

    renderHypotheses({onAskSeerAboutHypotheses});
    await screen.findAllByTestId('investigation-hypothesis');
    await userEvent.click(screen.getByRole('button', {name: 'Actions for hypotheses'}));
    await userEvent.click(await screen.findByRole('menuitemradio', {name: 'Ask Seer'}));

    expect(onAskSeerAboutHypotheses).toHaveBeenCalledTimes(1);
    expect(onAskSeerAboutHypotheses).toHaveBeenCalledWith([
      expect.objectContaining({id: 'hypothesis-1'}),
      expect.objectContaining({id: 'hypothesis-2'}),
      expect.objectContaining({id: 'hypothesis-3'}),
    ]);
  });

  it('offers only Ask Seer in a hypothesis menu', async () => {
    MockApiClient.addMockResponse({
      url: orchestrationUrl,
      body: InvestigationOrchestrationFixture(),
    });

    renderHypotheses({onAskSeer: jest.fn()});
    await screen.findAllByTestId('investigation-hypothesis');
    await userEvent.click(screen.getByRole('button', {name: /Hypotheses/}));
    await userEvent.click(
      await screen.findByRole('button', {
        name: 'Actions for Database or cache degradation delayed the response',
      })
    );

    expect(
      (await screen.findAllByRole('menuitemradio')).map(item => item.textContent)
    ).toEqual(['Ask Seer']);
  });

  it('shows no menus without Ask Seer handlers', async () => {
    MockApiClient.addMockResponse({
      url: orchestrationUrl,
      body: InvestigationOrchestrationFixture(),
    });

    renderHypotheses();
    await screen.findAllByTestId('investigation-hypothesis');
    await userEvent.click(screen.getByRole('button', {name: /Hypotheses/}));

    // Neither the panel's menu nor any card's.
    expect(screen.queryByRole('button', {name: /^Actions for/})).not.toBeInTheDocument();
  });

  it('leaves the panel menu off while no hypotheses have arrived', async () => {
    MockApiClient.addMockResponse({
      url: orchestrationUrl,
      body: InvestigationOrchestrationFixture({phase: 'investigating', hypotheses: []}),
    });

    renderHypotheses({onAskSeerAboutHypotheses: jest.fn(), phase: 'investigating'});

    await screen.findByTestId('seer-status-block');
    expect(
      screen.getByTestId('investigation-hypotheses-placeholder')
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Actions for hypotheses'})
    ).not.toBeInTheDocument();
  });

  it('renders hypotheses whose verification steps have not been planned yet', async () => {
    // `verificationSteps` is `required=False` with no default on the contract,
    // so a hypothesis the agent has only just formed arrives without the key at
    // all — not as an empty list.
    const hypotheses = InvestigationOrchestrationFixture().hypotheses.map(hypothesis => {
      const unplanned = {...hypothesis, effectiveStatus: 'pending' as const};
      delete unplanned.verificationSteps;
      return unplanned;
    });
    MockApiClient.addMockResponse({
      url: orchestrationUrl,
      body: InvestigationOrchestrationFixture({hypotheses, phase: 'investigating'}),
    });

    renderHypotheses();

    // Both the cards and the status block's tally read the steps, so rendering
    // at all is the assertion: either one throws on a missing list.
    expect(await screen.findAllByTestId('investigation-hypothesis')).toHaveLength(3);
    expect(screen.getAllByText('Formed')).toHaveLength(3);
  });

  it('holds the row open with placeholders until the first projection lands', async () => {
    MockApiClient.addMockResponse({
      url: orchestrationUrl,
      body: InvestigationOrchestrationFixture({phase: 'investigating'}),
    });

    renderHypotheses();

    expect(
      screen.getByTestId('investigation-hypotheses-placeholder')
    ).toBeInTheDocument();
    expect(screen.getByRole('button', {name: /Hypotheses/})).toBeInTheDocument();

    expect(await screen.findAllByTestId('investigation-hypothesis')).toHaveLength(3);
    expect(
      screen.queryByTestId('investigation-hypotheses-placeholder')
    ).not.toBeInTheDocument();
  });

  // `investigating` and `judging` included: the agent writes hypotheses as it
  // goes, so a run can reach them with none yet. Dropping the placeholders
  // there would reopen the blank window mid-run.
  it.each(['intake', 'broad_scan', 'planning', 'investigating', 'judging'] as const)(
    'holds the row open while the run is still in %s',
    async phase => {
      MockApiClient.addMockResponse({
        url: orchestrationUrl,
        body: InvestigationOrchestrationFixture({phase, hypotheses: []}),
      });

      renderHypotheses({phase});

      // The status block only renders once the projection is in, so this is
      // what separates holding the row open from the pre-projection panel.
      await screen.findByTestId('seer-status-block');
      expect(
        screen.getByTestId('investigation-hypotheses-placeholder')
      ).toBeInTheDocument();
    }
  );

  it('draws no placeholder for a run that is already past its hypotheses', async () => {
    MockApiClient.addMockResponse({
      url: orchestrationUrl,
      body: InvestigationOrchestrationFixture({phase: 'completed', hypotheses: []}),
    });

    renderHypotheses({phase: 'completed'});

    expect(
      screen.queryByTestId('investigation-hypotheses-placeholder')
    ).not.toBeInTheDocument();
    expect(await screen.findByTestId('seer-status-block')).toBeInTheDocument();
    expect(
      screen.queryByTestId('investigation-hypotheses-placeholder')
    ).not.toBeInTheDocument();
  });

  it('draws no placeholder while the run is awaiting input', async () => {
    MockApiClient.addMockResponse({
      url: orchestrationUrl,
      body: InvestigationOrchestrationFixture({
        phase: 'intake',
        status: 'awaiting_input',
        hypotheses: [],
      }),
    });

    renderHypotheses({phase: 'intake', status: 'awaiting_input'});

    expect(
      screen.queryByTestId('investigation-hypotheses-placeholder')
    ).not.toBeInTheDocument();
    expect(await screen.findByTestId('seer-status-block')).toBeInTheDocument();
    expect(
      screen.queryByTestId('investigation-hypotheses-placeholder')
    ).not.toBeInTheDocument();
    expect(screen.queryByRole('button', {name: /Hypotheses/})).not.toBeInTheDocument();
  });

  it('still shows hypotheses that exist while the run is awaiting input', async () => {
    MockApiClient.addMockResponse({
      url: orchestrationUrl,
      body: InvestigationOrchestrationFixture({
        phase: 'investigating',
        status: 'awaiting_input',
      }),
    });

    renderHypotheses({phase: 'investigating', status: 'awaiting_input'});

    expect(await screen.findAllByTestId('investigation-hypothesis')).toHaveLength(3);
  });

  it('hides the status block once the run has completed', async () => {
    MockApiClient.addMockResponse({
      url: orchestrationUrl,
      body: InvestigationOrchestrationFixture({phase: 'completed', status: 'completed'}),
    });

    renderHypotheses({phase: 'completed'});

    expect(await screen.findAllByTestId('investigation-hypothesis')).toHaveLength(3);
    expect(screen.queryByTestId('seer-status-block')).not.toBeInTheDocument();
  });

  it.each([
    ['processing', 'reporting'],
    ['awaiting_input', 'intake'],
    ['failed', 'failed'],
    ['cancelled', 'cancelled'],
  ] as const)('keeps the status block while the run is %s', async (status, phase) => {
    MockApiClient.addMockResponse({
      url: orchestrationUrl,
      body: InvestigationOrchestrationFixture({phase, status}),
    });

    renderHypotheses({phase});

    expect(await screen.findByTestId('seer-status-block')).toBeInTheDocument();
  });

  it('offers no question form on a run waiting on its question', async () => {
    MockApiClient.addMockResponse({
      url: orchestrationUrl,
      body: InvestigationOrchestrationFixture({
        phase: 'intake',
        status: 'awaiting_input',
        sourceType: 'manual',
        hypotheses: [],
        pendingInput: {
          missingFields: ['prompt'],
          prompt: 'Provide the missing investigation context to begin the broad scan.',
        },
      }),
    });

    renderHypotheses();

    expect(await screen.findByTestId('seer-status-block')).toBeInTheDocument();
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
  });
});
