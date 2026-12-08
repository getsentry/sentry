import {render, screen} from 'sentry-test/reactTestingLibrary';

import {InvestigationNotebookPreview} from '.';

describe('InvestigationNotebookPreview', () => {
  const investigation = {id: '42', title: 'Checkout latency', status: 'active'} as const;

  it.each([
    ['pending', 'intake', 'Waiting for a worker', 'Queued'],
    ['processing', 'broad_scan', 'Seer is gathering context', 'Running…'],
  ])('shows progress for a %s run', (runStatus, runPhase, heading, badge) => {
    render(
      <InvestigationNotebookPreview
        investigation={{...investigation, runStatus, runPhase}}
      />
    );
    expect(screen.getByRole('heading', {name: heading})).toBeVisible();
    expect(screen.getByText(badge)).toBeVisible();
  });

  it('omits the preview when the activity has no findings or progress', () => {
    render(<InvestigationNotebookPreview investigation={investigation} />);
    expect(
      screen.queryByRole('region', {name: 'Investigation details'})
    ).not.toBeInTheDocument();
  });
});
