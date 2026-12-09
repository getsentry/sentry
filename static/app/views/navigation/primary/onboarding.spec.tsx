import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {OnboardingTaskKey} from 'sentry/types/onboarding';
import {NavigationTourProvider} from 'sentry/views/navigation/navigationTour';
import {PrimaryNavigationContextProvider} from 'sentry/views/navigation/primaryNavigationContext';

import {PrimaryNavigationOnboarding} from './onboarding';

function renderOnboarding(features: string[]) {
  const organization = OrganizationFixture({
    features,
    onboardingTasks: [
      {
        task: OnboardingTaskKey.FIRST_PROJECT,
        status: 'complete',
        completionSeen: undefined,
        dateCompleted: undefined,
      },
    ],
  });

  return render(
    <PrimaryNavigationContextProvider>
      <NavigationTourProvider>
        <PrimaryNavigationOnboarding />
      </NavigationTourProvider>
    </PrimaryNavigationContextProvider>,
    {organization}
  );
}

describe('PrimaryNavigationOnboarding', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/onboarding-tasks/',
      method: 'GET',
      body: {onboardingTasks: []},
    });
    MockApiClient.addMockResponse({url: '/assistant/', body: []});
  });

  it('loads the quick start item for organizations with the onboarding feature', async () => {
    renderOnboarding(['onboarding']);

    expect(await screen.findByRole('button', {name: 'Onboarding'})).toBeInTheDocument();
  });

  it('renders nothing for organizations without the onboarding feature', () => {
    const {container} = renderOnboarding([]);

    expect(container).toBeEmptyDOMElement();
  });
});
