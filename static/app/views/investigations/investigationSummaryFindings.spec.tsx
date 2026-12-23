import {render, screen} from 'sentry-test/reactTestingLibrary';

import {InvestigationSummaryFindings} from './investigationSummaryFindings';

describe('InvestigationSummaryFindings', () => {
  it('lists labeled description lines under the summary sentence', () => {
    render(
      <InvestigationSummaryFindings
        summary="Seer's LLM calls failed for about a minute"
        summaryDescription={
          'Impact: 424 calls failed\nConfirmed cause: llm-proxy was unreachable during a rollout.'
        }
      />
    );

    expect(
      screen.getByText("Seer's LLM calls failed for about a minute.")
    ).toBeInTheDocument();
    expect(screen.getAllByRole('term').map(term => term.textContent)).toEqual([
      'Impact',
      'Confirmed cause',
    ]);
    expect(screen.getAllByRole('definition').map(value => value.textContent)).toEqual([
      '424 calls failed.',
      'llm-proxy was unreachable during a rollout.',
    ]);
  });

  it('keeps an unlabeled description as one paragraph', () => {
    render(
      <InvestigationSummaryFindings
        summary="Errors rose across releases"
        summaryDescription={
          'All active releases increased together.\nKey evidence: shared database latency'
        }
      />
    );

    expect(
      screen.getByText(
        'Errors rose across releases. All active releases increased together. Key evidence: shared database latency.'
      )
    ).toBeInTheDocument();
    expect(screen.queryByRole('term')).not.toBeInTheDocument();
  });
});
