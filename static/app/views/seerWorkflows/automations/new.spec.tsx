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

  it('asks what kind of automation to create before showing a form', () => {
    render(<NewAutomationPage />, {
      organization,
      initialRouterConfig: {location: {pathname}},
    });

    expect(
      screen.getByRole('heading', {
        name: 'What kind of automation do you want to create?',
      })
    ).toBeInTheDocument();
    expect(screen.queryByText('Environments')).not.toBeInTheDocument();
  });

  it('opens the scheduled form with a required prompt for a custom automation', async () => {
    const {router} = render(<NewAutomationPage />, {
      organization,
      initialRouterConfig: {location: {pathname}},
    });

    await userEvent.click(screen.getByRole('button', {name: 'Create Custom automation'}));

    expect(await screen.findByRole('textbox', {name: 'Name'})).toHaveValue(
      'Custom automation'
    );
    expect(
      screen.queryByText(/Leave empty to have Seer run Autofix/)
    ).not.toBeInTheDocument();
    expect(screen.getByText('Environments')).toBeInTheDocument();
    expect(router.location.query.start).toBe('custom');
  });

  it('opens the monitor form from the Breached Metrics template', async () => {
    const {router} = render(<NewAutomationPage />, {
      organization,
      initialRouterConfig: {location: {pathname}},
    });

    await userEvent.click(screen.getByRole('button', {name: 'Create Breached Metrics'}));

    expect(
      await screen.findByRole('button', {name: 'Connect monitors'})
    ).toBeInTheDocument();
    expect(router.location.query.start).toBe('breached_metrics');
  });

  it('opens a scheduled form without a prompt from the Agentic Triage template', async () => {
    render(<NewAutomationPage />, {
      organization,
      initialRouterConfig: {location: {pathname}},
    });

    await userEvent.click(screen.getByRole('button', {name: 'Create Agentic Triage'}));

    expect(await screen.findByRole('textbox', {name: 'Name'})).toHaveValue(
      'Agentic Triage'
    );
    expect(screen.getByRole('textbox', {name: 'Prompt'})).toHaveValue('');
  });

  it('shows the first step for an unknown start param', () => {
    render(<NewAutomationPage />, {
      organization,
      initialRouterConfig: {location: {pathname, query: {start: 'nonsense'}}},
    });

    expect(
      screen.getByRole('button', {name: 'Create Custom automation'})
    ).toBeInTheDocument();
  });
});
