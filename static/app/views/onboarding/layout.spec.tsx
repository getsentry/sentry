import {render, screen} from 'sentry-test/reactTestingLibrary';

import {useAnalyticsArea} from 'sentry/components/analyticsArea';

import OnboardingLayout from './layout';

function AreaProbe() {
  return <div>{useAnalyticsArea()}</div>;
}

const routeConfig = {
  route: '/onboarding/:orgId/:step/',
  children: [{index: true, element: <AreaProbe />}],
};

describe('OnboardingLayout', () => {
  it('nests the current step under the onboarding area', () => {
    render(<OnboardingLayout />, {
      initialRouterConfig: {
        ...routeConfig,
        location: {pathname: '/onboarding/org-slug/scm-connect/'},
      },
    });

    expect(screen.getByText('onboarding.scm-connect')).toBeInTheDocument();
  });

  it('does not put unknown steps in the area name', () => {
    render(<OnboardingLayout />, {
      initialRouterConfig: {
        ...routeConfig,
        location: {pathname: '/onboarding/org-slug/not-a-step/'},
      },
    });

    expect(screen.getByText('onboarding')).toBeInTheDocument();
  });
});
