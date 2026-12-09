import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {ManualInstrumentationNote} from './llmOnboardingInstructions';

describe('ManualInstrumentationNote', () => {
  const docsLink = <a href="https://docs.sentry.io">docs</a>;

  it('does not name a copy button that only some setup pages show', () => {
    const organization = OrganizationFixture();

    render(<ManualInstrumentationNote docsLink={docsLink} />, {organization});

    expect(screen.getByText(/let an AI coding agent do it for you/)).toBeInTheDocument();
    expect(screen.queryByText(/Copy instructions/)).not.toBeInTheDocument();
  });
});
