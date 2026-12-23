import {renderWithOnboardingLayout} from 'sentry-test/onboarding/renderWithOnboardingLayout';
import {screen} from 'sentry-test/reactTestingLibrary';
import {textWithMarkupMatcher} from 'sentry-test/utils';

import {ConfigStore} from 'sentry/stores/configStore';

import {docs} from '.';

describe('apple-ios onboarding docs', () => {
  beforeEach(() => {
    ConfigStore.set('isSelfHosted', false);
  });

  it('renders docs correctly', async () => {
    renderWithOnboardingLayout(docs);

    expect(
      await screen.findByText(
        textWithMarkupMatcher(
          /Add Sentry automatically to your app with the Sentry wizard/
        )
      )
    ).toBeInTheDocument();

    expect(
      screen.getByRole('heading', {name: /automatic configuration/i})
    ).toBeInTheDocument();

    expect(
      screen.getByRole('heading', {name: /manual configuration/i})
    ).toBeInTheDocument();
  });

  it('runs the wizard right after the Homebrew install on sentry.io', async () => {
    renderWithOnboardingLayout(docs);

    expect(
      await screen.findByText(
        textWithMarkupMatcher(
          /brew install getsentry\/tools\/sentry && sentry wizard \S+\/\S+ ios/
        )
      )
    ).toBeInTheDocument();
  });

  it('logs in to a self-hosted instance between the Homebrew install and the wizard', async () => {
    ConfigStore.set('isSelfHosted', true);

    renderWithOnboardingLayout(docs);

    expect(
      await screen.findByText(
        textWithMarkupMatcher(
          /brew install getsentry\/tools\/sentry\n# Self-hosted Sentry: .+\nsentry auth login --url https:\/\/sentry-jest-tests\.example\.com\/\nsentry wizard \S+\/\S+ ios/
        )
      )
    ).toBeInTheDocument();
  });

  it('has metrics onboarding configuration', () => {
    expect(docs.metricsOnboarding).toBeDefined();
    expect(docs.metricsOnboarding?.install).toBeDefined();
    expect(docs.metricsOnboarding?.configure).toBeDefined();
    expect(docs.metricsOnboarding?.verify).toBeDefined();
  });
});
