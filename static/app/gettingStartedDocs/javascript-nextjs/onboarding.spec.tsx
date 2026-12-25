import {renderWithOnboardingLayout} from 'sentry-test/onboarding/renderWithOnboardingLayout';
import {screen} from 'sentry-test/reactTestingLibrary';
import {textWithMarkupMatcher} from 'sentry-test/utils';

import {ProductSolution} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {ConfigStore} from 'sentry/stores/configStore';

import {docs} from '.';

describe('javascript-nextjs onboarding docs', () => {
  beforeEach(() => {
    ConfigStore.set('isSelfHosted', false);
  });

  it('renders onboarding docs correctly', () => {
    renderWithOnboardingLayout(docs);

    // Renders main headings
    expect(
      screen.getByRole('heading', {name: 'Automatic Configuration (Recommended)'})
    ).toBeInTheDocument();

    // Includes configure statement
    expect(
      screen.getByText(textWithMarkupMatcher(/npx sentry@latest wizard \S+\/\S+ nextjs/))
    ).toBeInTheDocument();

    // States the minimum supported Next.js version
    expect(
      screen.getByText(textWithMarkupMatcher(/requires Next\.js 14 or later/))
    ).toBeInTheDocument();
  });

  it('logs in to a self-hosted instance before the wizard', () => {
    ConfigStore.set('isSelfHosted', true);

    renderWithOnboardingLayout(docs);

    expect(
      screen.getByText(
        textWithMarkupMatcher(
          /npx sentry@latest auth login --url https:\/\/sentry-jest-tests\.example\.com\/\s+npx sentry@latest wizard \S+\/\S+ nextjs/
        )
      )
    ).toBeInTheDocument();
  });

  it('displays the verify instructions', () => {
    renderWithOnboardingLayout(docs, {
      selectedProducts: [
        ProductSolution.ERROR_MONITORING,
        ProductSolution.PERFORMANCE_MONITORING,
        ProductSolution.SESSION_REPLAY,
      ],
    });

    expect(
      screen.getByText(textWithMarkupMatcher(/sentry-example-page/))
    ).toBeInTheDocument();
  });

  it('has metrics onboarding configuration', () => {
    expect(docs.metricsOnboarding).toBeDefined();
    expect(docs.metricsOnboarding?.install).toBeDefined();
    expect(docs.metricsOnboarding?.configure).toBeDefined();
    expect(docs.metricsOnboarding?.verify).toBeDefined();
  });

  it('does not show Metrics in next steps when metrics is not selected', () => {
    renderWithOnboardingLayout(docs, {
      selectedProducts: [
        ProductSolution.ERROR_MONITORING,
        ProductSolution.PERFORMANCE_MONITORING,
      ],
    });

    expect(screen.queryByText('Application Metrics')).not.toBeInTheDocument();
  });
});
