import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {ProjectsStore} from 'sentry/stores/projectsStore';

import NewAutomationPage from './new';

describe('NewAutomationPage', () => {
  const organization = OrganizationFixture({features: ['seer-automations']});
  const pathname = '/organizations/org-slug/seer/automations/new/';

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/integrations/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/detectors/`,
      body: [],
    });
    ProjectsStore.loadInitialData([ProjectFixture({id: '1', slug: 'checkout-api'})]);
  });

  it.each([
    {card: /Custom automation/, start: 'custom', name: 'Custom automation'},
    {card: /Agentic Triage/, start: 'agentic_triage', name: 'Agentic Triage'},
    {
      card: /Breached Metrics/,
      start: 'breached_metrics',
      name: 'Breached Metric Investigation',
    },
  ])('opens the $start form from its card', async ({card, start, name}) => {
    const {router} = render(<NewAutomationPage />, {
      organization,
      initialRouterConfig: {location: {pathname}},
    });

    await userEvent.click(screen.getByRole('button', {name: card}));

    const nameInput = await screen.findByRole('textbox', {name: 'Name'});
    expect(nameInput).toHaveValue(name);
    expect(nameInput).toHaveAttribute('data-1p-ignore');
    expect(router.location.query.start).toBe(start);
  });
});
