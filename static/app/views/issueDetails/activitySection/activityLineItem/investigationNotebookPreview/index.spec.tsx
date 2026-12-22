import {render, screen} from 'sentry-test/reactTestingLibrary';

import {InvestigationNotebookPreview} from '.';

describe('InvestigationNotebookPreview', () => {
  const investigation = {id: '42', title: 'Checkout latency', status: 'active'} as const;

  it('omits the preview when the activity has no findings or suggested actions', () => {
    render(<InvestigationNotebookPreview investigation={investigation} />);
    expect(
      screen.queryByRole('region', {name: 'Investigation details'})
    ).not.toBeInTheDocument();
  });
});
