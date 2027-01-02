import {renderWithOnboardingLayout} from 'sentry-test/onboarding/renderWithOnboardingLayout';
import {screen} from 'sentry-test/reactTestingLibrary';
import {textWithMarkupMatcher} from 'sentry-test/utils';

import {ProductSolution} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {docs as androidDocs} from 'sentry/gettingStartedDocs/android';
import {docs as reactDocs} from 'sentry/gettingStartedDocs/javascript-react';

const ON_ERROR_ONLY = {sessionSampleRate: 0, onErrorSampleRate: 1};

describe('useReplaySampleRates', () => {
  it('writes the rates from the server into the onboarding snippet', async () => {
    renderWithOnboardingLayout(reactDocs, {
      selectedProducts: [
        ProductSolution.ERROR_MONITORING,
        ProductSolution.SESSION_REPLAY,
      ],
      replaySampleRates: ON_ERROR_ONLY,
    });

    expect(
      await screen.findByText(textWithMarkupMatcher(/replaysSessionSampleRate: 0\.0/))
    ).toBeInTheDocument();
    expect(
      screen.getByText(textWithMarkupMatcher(/replaysOnErrorSampleRate: 1\.0/))
    ).toBeInTheDocument();
  });

  it('writes the rates from the server into the replay onboarding and verify step', async () => {
    renderWithOnboardingLayout(androidDocs, {
      configType: 'replayOnboarding',
      replaySampleRates: ON_ERROR_ONLY,
    });

    expect(
      await screen.findByText(
        textWithMarkupMatcher(/sessionReplay\.sessionSampleRate = 0\.0/)
      )
    ).toBeInTheDocument();
    expect(screen.getByText(/trigger an error in your app/)).toBeInTheDocument();
  });

  it('shows the default rates until the server responds', () => {
    renderWithOnboardingLayout(reactDocs, {
      selectedProducts: [
        ProductSolution.ERROR_MONITORING,
        ProductSolution.SESSION_REPLAY,
      ],
      replaySampleRates: ON_ERROR_ONLY,
    });

    expect(
      screen.getByText(textWithMarkupMatcher(/replaysSessionSampleRate: 0\.1/))
    ).toBeInTheDocument();
  });
});
