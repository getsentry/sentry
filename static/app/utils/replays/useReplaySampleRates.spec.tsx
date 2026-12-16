import {renderWithOnboardingLayout} from 'sentry-test/onboarding/renderWithOnboardingLayout';
import {screen} from 'sentry-test/reactTestingLibrary';
import {textWithMarkupMatcher} from 'sentry-test/utils';

import {ProductSolution} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {docs as androidDocs} from 'sentry/gettingStartedDocs/android';
import {docs as reactDocs} from 'sentry/gettingStartedDocs/javascript-react';
import {registerOverride} from 'sentry/overrideRegistry';

describe('useReplaySampleRates', () => {
  beforeAll(() => {
    registerOverride('react-hook:use-replay-sample-rates', () => ({
      sessionSampleRate: 0,
      onErrorSampleRate: 1,
    }));
  });

  it('writes the override rates into the onboarding snippet', () => {
    renderWithOnboardingLayout(reactDocs, {
      selectedProducts: [
        ProductSolution.ERROR_MONITORING,
        ProductSolution.SESSION_REPLAY,
      ],
    });

    expect(
      screen.getByText(textWithMarkupMatcher(/replaysSessionSampleRate: 0\.0/))
    ).toBeInTheDocument();
    expect(
      screen.getByText(textWithMarkupMatcher(/replaysOnErrorSampleRate: 1\.0/))
    ).toBeInTheDocument();
  });

  it('writes the override rates into the replay onboarding and verify step', () => {
    renderWithOnboardingLayout(androidDocs, {configType: 'replayOnboarding'});

    expect(
      screen.getByText(textWithMarkupMatcher(/sessionReplay\.sessionSampleRate = 0\.0/))
    ).toBeInTheDocument();
    expect(screen.getByText(/trigger an error in your app/)).toBeInTheDocument();
  });
});
