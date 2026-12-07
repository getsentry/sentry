import {render, screen} from 'sentry-test/reactTestingLibrary';

import {OnboardingContextProvider} from 'sentry/components/onboarding/onboardingContext';

import {OnboardingWithoutContext} from './onboarding';

// The real welcome step needs several network mocks that are irrelevant here.
jest.mock('./components/newWelcome', () => ({
  NewWelcomeUI: function MockWelcome() {
    const {useAnalyticsArea: useArea} = require('sentry/components/analyticsArea');
    return <div data-test-id="area">{useArea()}</div>;
  },
}));

describe('Onboarding analytics area', () => {
  it('nests the current step under the onboarding area', () => {
    render(
      <OnboardingContextProvider>
        <OnboardingWithoutContext />
      </OnboardingContextProvider>,
      {
        initialRouterConfig: {
          location: {pathname: '/onboarding/org-slug/welcome/'},
          route: '/onboarding/:orgId/:step/',
        },
      }
    );

    expect(screen.getByTestId('area')).toHaveTextContent('onboarding.welcome');
  });
});
