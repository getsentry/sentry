import type {ComponentProps} from 'react';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {
  InvestigationHypothesesFixture,
  InvestigationWorkflowReportFixture,
} from 'sentry/views/investigations/fixtures';

import {WorkflowInvestigationReport} from './workflowInvestigationReport';

const runningProps = {
  notebookId: 'investigation-1',
  report: InvestigationWorkflowReportFixture({
    active: true,
    status: 'running',
    phase: 'investigating',
  }),
  statusBlock: {variant: 'running', title: 'Seer is checking for evidence'},
} satisfies ComponentProps<typeof WorkflowInvestigationReport>;

describe('WorkflowInvestigationReport', () => {
  it('tallies the verdicts in the panel header', () => {
    render(<WorkflowInvestigationReport {...runningProps} />);

    expect(screen.getByRole('button', {name: /Hypotheses/})).toHaveAccessibleName(
      'Hypotheses 1 supported • 1 inconclusive • 1 refuted'
    );
  });

  it.each([
    {active: true, status: 'running', phase: 'investigating', expanded: 'true'},
    {active: true, status: 'running', phase: 'reporting', expanded: 'false'},
    {active: true, status: 'running', phase: 'metadata', expanded: 'false'},
    {active: false, status: 'succeeded', phase: 'completed', expanded: 'false'},
    {active: false, status: 'failed', phase: 'failed', expanded: 'true'},
    {active: false, status: 'cancelled', phase: 'cancelled', expanded: 'true'},
  ] as const)(
    'loads a $status run in $phase with expanded=$expanded',
    ({expanded, ...run}) => {
      render(
        <WorkflowInvestigationReport
          {...runningProps}
          report={InvestigationWorkflowReportFixture(run)}
        />
      );

      expect(screen.getByRole('button', {name: /Hypotheses/})).toHaveAttribute(
        'aria-expanded',
        expanded
      );
    }
  );

  it('stays open when the run finishes while the viewer is on the page', () => {
    const {rerender} = render(<WorkflowInvestigationReport {...runningProps} />);

    rerender(
      <WorkflowInvestigationReport
        {...runningProps}
        report={InvestigationWorkflowReportFixture()}
      />
    );

    expect(screen.getByTestId('investigation-hypotheses')).toBeVisible();
  });

  it('keeps the panel closed across updates once the viewer closes it', async () => {
    const {rerender} = render(<WorkflowInvestigationReport {...runningProps} />);
    await userEvent.click(screen.getByRole('button', {name: /Hypotheses/}));

    rerender(
      <WorkflowInvestigationReport {...runningProps} report={{...runningProps.report}} />
    );

    expect(screen.getByTestId('investigation-hypotheses')).not.toBeVisible();
  });

  it('holds the row open with placeholders while hypotheses are on their way', () => {
    render(
      <WorkflowInvestigationReport
        {...runningProps}
        report={{...runningProps.report, awaitingHypotheses: true, hypotheses: []}}
        onAskSeerAboutHypotheses={jest.fn()}
      />
    );

    expect(
      screen.getByTestId('investigation-hypotheses-placeholder')
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Actions for hypotheses'})
    ).not.toBeInTheDocument();
  });

  it('shows no hypotheses row when none are expected', () => {
    render(
      <WorkflowInvestigationReport
        {...runningProps}
        report={{...runningProps.report, hypotheses: []}}
      />
    );

    expect(screen.queryByRole('button', {name: /Hypotheses/})).not.toBeInTheDocument();
  });

  it('shows no menus without handlers', () => {
    render(<WorkflowInvestigationReport {...runningProps} />);

    expect(screen.queryByRole('button', {name: /^Actions for/})).not.toBeInTheDocument();
  });

  it('renders hypotheses whose verification steps have not been planned yet', () => {
    const hypotheses = InvestigationHypothesesFixture().map(hypothesis => ({
      ...hypothesis,
      effectiveStatus: 'pending' as const,
      verificationSteps: undefined,
    }));
    render(
      <WorkflowInvestigationReport
        {...runningProps}
        report={{...runningProps.report, hypotheses}}
      />
    );

    expect(screen.getAllByText('Formed')).toHaveLength(3);
  });
});
