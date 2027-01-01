import {render, screen} from 'sentry-test/reactTestingLibrary';

import {useAnalyticsArea} from 'sentry/components/analyticsArea';

import OnboardingLayout from './layout';

function AreaProbe() {
  return <div>{useAnalyticsArea()}</div>;
}

describe('OnboardingLayout', () => {
  it('nests the current step under the onboarding area', () => {
    render(<OnboardingLayout />, {
      initialRouterConfig: {
        location: {pathname: '/onboarding/org-slug/scm-connect/'},
        route: '/onboarding/:orgId/:step/',
        children: [{index: true, element: <AreaProbe />}],
      },
    });

    expect(screen.getByText('onboarding.scm-connect')).toBeInTheDocument();
  });

  it('does not put unknown steps in the area name', () => {
    render(<OnboardingLayout />, {
      initialRouterConfig: {
        location: {pathname: '/onboarding/org-slug/not-a-step/'},
        route: '/onboarding/:orgId/:step/',
        children: [{index: true, element: <AreaProbe />}],
      },
    });

    expect(screen.getByText('onboarding')).toBeInTheDocument();
  });
});
