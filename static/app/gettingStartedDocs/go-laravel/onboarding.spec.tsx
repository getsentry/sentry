import {renderWithOnboardingLayout} from 'sentry-test/onboarding/renderWithOnboardingLayout';
import {screen} from 'sentry-test/reactTestingLibrary';
import {textWithMarkupMatcher} from 'sentry-test/utils';

import {docs} from '.';

describe('go-laravel onboarding docs', () => {
  it('renders onboarding docs correctly', () => {
    renderWithOnboardingLayout(docs);

    expect(screen.getByRole('heading', {name: 'Install'})).toBeInTheDocument();
    expect(screen.getByRole('heading', {name: 'Configure SDK'})).toBeInTheDocument();
    expect(
      screen.getByRole('heading', {name: 'Send Traces (Optional)'})
    ).toBeInTheDocument();
    expect(screen.getByRole('heading', {name: 'Verify'})).toBeInTheDocument();
  });

  it('adds the DSN to the .env file', () => {
    renderWithOnboardingLayout(docs);

    expect(
      screen.getByText(textWithMarkupMatcher(/SENTRY_DSN=test-dsn/))
    ).toBeInTheDocument();
  });

  it('points the OTLP trace export at the project endpoint', () => {
    renderWithOnboardingLayout(docs);

    expect(
      screen.getByText(
        textWithMarkupMatcher(/OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=test-otlp_traces/)
      )
    ).toBeInTheDocument();
  });
});
