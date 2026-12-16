import {renderWithOnboardingLayout} from 'sentry-test/onboarding/renderWithOnboardingLayout';
import {screen} from 'sentry-test/reactTestingLibrary';
import {textWithMarkupMatcher} from 'sentry-test/utils';

import {docs} from '.';

describe('rust-laravel onboarding docs', () => {
  it('renders onboarding docs correctly', () => {
    renderWithOnboardingLayout(docs);

    expect(screen.getByRole('heading', {name: 'Install'})).toBeInTheDocument();
    expect(screen.getByRole('heading', {name: 'Configure SDK'})).toBeInTheDocument();
    expect(
      screen.getByRole('heading', {name: 'Send Traces (Optional)'})
    ).toBeInTheDocument();
    expect(screen.getByRole('heading', {name: 'Verify'})).toBeInTheDocument();
  });

  it('sets up the SDK in the Laravel application builder', () => {
    renderWithOnboardingLayout(docs);

    expect(
      screen.getByText(textWithMarkupMatcher(/\.dsn\("test-dsn"\)/))
    ).toBeInTheDocument();
    expect(
      screen.getByText(textWithMarkupMatcher(/app\.resolve::<ClientInitGuard>\(\)/))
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
