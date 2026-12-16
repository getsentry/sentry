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

  it('asks what the automation should do before showing a form', () => {
    render(<NewAutomationPage />, {
      organization,
      initialRouterConfig: {location: {pathname}},
    });

    expect(
      screen.getByRole('heading', {name: 'What do you want your automation to do?'})
    ).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Continue'})).toBeDisabled();
    expect(screen.queryByText('Environments')).not.toBeInTheDocument();
  });

  it('carries the name and prompt into the scheduled form', async () => {
    const {router} = render(<NewAutomationPage />, {
      organization,
      initialRouterConfig: {location: {pathname}},
    });

    await userEvent.type(
      screen.getByRole('textbox', {name: 'Automation name'}),
      'Checkout digest'
    );
    await userEvent.type(
      screen.getByRole('textbox', {name: 'Prompt'}),
      'Summarize new checkout errors'
    );
    await userEvent.click(screen.getByRole('button', {name: 'Continue'}));

    expect(await screen.findByRole('textbox', {name: 'Name'})).toHaveValue(
      'Checkout digest'
    );
    expect(screen.getByRole('textbox', {name: 'Prompt'})).toHaveValue(
      'Summarize new checkout errors'
    );
    expect(screen.getByText('Environments')).toBeInTheDocument();
    expect(router.location.query.start).toBe('prompt');
  });

  it('opens the monitor form from the Breached Metrics template', async () => {
    const {router} = render(<NewAutomationPage />, {
      organization,
      initialRouterConfig: {location: {pathname}},
    });

    await userEvent.click(screen.getByRole('button', {name: /Breached Metrics/}));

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

    await userEvent.click(screen.getByRole('button', {name: /Agentic Triage/}));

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

    expect(screen.getByRole('button', {name: 'Continue'})).toBeInTheDocument();
  });
});
