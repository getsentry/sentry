import {renderWithOnboardingLayout} from 'sentry-test/onboarding/renderWithOnboardingLayout';
import {screen} from 'sentry-test/reactTestingLibrary';
import {textWithMarkupMatcher} from 'sentry-test/utils';

import {docs} from '.';

describe('rust-tracing onboarding docs', () => {
  it('renders onboarding docs correctly', async () => {
    renderWithOnboardingLayout(docs, {
      releaseRegistry: {'sentry.rust': {version: '1.99.9'}},
    });

    expect(screen.getByRole('heading', {name: 'Install'})).toBeInTheDocument();
    expect(screen.getByRole('heading', {name: 'Configure SDK'})).toBeInTheDocument();
    expect(screen.getByRole('heading', {name: 'Verify'})).toBeInTheDocument();

    expect(
      await screen.findByText(textWithMarkupMatcher(/sentry = { version = "1\.99\.9"/))
    ).toBeInTheDocument();
    expect(
      screen.getByText(textWithMarkupMatcher(/\.dsn\("test-dsn"\)/))
    ).toBeInTheDocument();
  });
});
