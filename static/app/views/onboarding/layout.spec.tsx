import {render, screen} from 'sentry-test/reactTestingLibrary';

import {useAnalyticsArea} from 'sentry/components/analyticsArea';

import OnboardingLayout from './layout';

function AreaProbe() {
  return <div>{useAnalyticsArea()}</div>;
}

function renderAt(pathname: string) {
  return render(<OnboardingLayout />, {
    initialRouterConfig: {
      location: {pathname},
      route: '/onboarding/:orgId/:step/',
      children: [{index: true, element: <AreaProbe />}],
    },
  });
}

describe('OnboardingLayout', () => {
  it('nests the current step under the onboarding area', () => {
    renderAt('/onboarding/org-slug/scm-connect/');

    expect(screen.getByText('onboarding.scm-connect')).toBeInTheDocument();
  });

  it('does not put unknown steps in the area name', () => {
    renderAt('/onboarding/org-slug/not-a-step/');

    expect(screen.getByText('onboarding')).toBeInTheDocument();
  });
});
