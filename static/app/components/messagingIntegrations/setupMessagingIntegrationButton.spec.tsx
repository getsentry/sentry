import {GitHubIntegrationProviderFixture} from 'sentry-fixture/githubIntegrationProvider';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {
  render,
  renderGlobalModal,
  screen,
  userEvent,
} from 'sentry-test/reactTestingLibrary';

import {registerOverride} from 'sentry/overrideRegistry';
import {trackAnalytics} from 'sentry/utils/analytics';

import {
  MessagingIntegrationAnalyticsView,
  SetupMessagingIntegrationButton,
} from './setupMessagingIntegrationButton';

jest.mock('sentry/utils/analytics');

function setupCtaViews() {
  return jest
    .mocked(trackAnalytics)
    .mock.calls.filter(([eventKey]) => eventKey === 'integrations.setup_cta_viewed');
}

describe('SetupAlertIntegrationButton', () => {
  const organization = OrganizationFixture();
  const providers = (providerKey: string) => [
    GitHubIntegrationProviderFixture({key: providerKey}),
  ];
  const providerKeys = ['slack', 'discord', 'msteams'];
  let mockResponses: jest.Mock[] = [];

  const getComponent = () => (
    <SetupMessagingIntegrationButton
      analyticsView={MessagingIntegrationAnalyticsView.ALERT_RULE_CREATION}
    />
  );

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    mockResponses = [];
    providerKeys.forEach(providerKey => {
      mockResponses.push(
        MockApiClient.addMockResponse({
          url: `/organizations/${organization.slug}/config/integrations/`,
          body: {providers: providers(providerKey)},
          match: [MockApiClient.matchQuery({provider_key: providerKey})],
        })
      );
    });
  });

  it('renders when no integration is installed', async () => {
    mockResponses.push(
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/integrations/`,
        body: [{status: 'disabled'}, {status: 'disabled'}, {status: 'disabled'}],
        match: [MockApiClient.matchQuery({integrationType: 'messaging'})],
      })
    );
    render(getComponent(), {organization});
    mockResponses.forEach(mock => {
      expect(mock).toHaveBeenCalled();
    });
    await screen.findByRole('button', {name: /connect to messaging/i});
    expect(setupCtaViews()).toEqual([
      [
        'integrations.setup_cta_viewed',
        {
          organization,
          integration: 'messaging',
          view: MessagingIntegrationAnalyticsView.ALERT_RULE_CREATION,
          variant: undefined,
        },
      ],
    ]);
  });

  it('does not count a view from a user who cannot install integrations', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/integrations/`,
      body: [],
      match: [MockApiClient.matchQuery({integrationType: 'messaging'})],
    });
    render(getComponent(), {organization: OrganizationFixture({access: []})});

    await screen.findByRole('button', {name: /connect to messaging/i});
    expect(setupCtaViews()).toEqual([]);
  });

  it('does not render button if alert integration installed', () => {
    mockResponses.push(
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/integrations/`,
        body: [{status: 'active'}, {status: 'disabled'}, {status: 'disabled'}],
        match: [MockApiClient.matchQuery({integrationType: 'messaging'})],
      })
    );
    render(getComponent(), {organization});
    mockResponses.forEach(mock => {
      expect(mock).toHaveBeenCalled();
    });
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
    expect(setupCtaViews()).toEqual([]);
  });

  it('opens modal when clicked', async () => {
    mockResponses.push(
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/integrations/`,
        body: [{status: 'disabled'}, {status: 'disabled'}, {status: 'disabled'}],
        match: [MockApiClient.matchQuery({integrationType: 'messaging'})],
      })
    );
    render(getComponent(), {organization});
    mockResponses.forEach(mock => {
      expect(mock).toHaveBeenCalled();
    });
    renderGlobalModal();
    const button = await screen.findByRole('button', {name: /connect to messaging/i});
    await userEvent.click(button);
    expect(await screen.findByRole('dialog')).toBeInTheDocument();
  });

  it('does not render button if API errors', () => {
    mockResponses.push(
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/integrations/`,
        statusCode: 400,
        body: {error: 'internal error'},
        match: [MockApiClient.matchQuery({integrationType: 'messaging'})],
      })
    );
    render(getComponent(), {organization});
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });

  it('disables button if user does not have integration feature', async () => {
    mockResponses.push(
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/integrations/`,
        body: [{status: 'disabled'}, {status: 'disabled'}, {status: 'disabled'}],
        match: [MockApiClient.matchQuery({integrationType: 'messaging'})],
      })
    );

    registerOverride('integrations:feature-gates', () => {
      return {
        IntegrationFeatures: p =>
          p.children({
            disabled: true,
            disabledReason: 'some reason',
            ungatedFeatures: p.features,
            gatedFeatureGroups: [],
          }),
        FeatureList: p => (p.provider = (providers as any)[0]),
      };
    });

    render(getComponent(), {organization});
    mockResponses.forEach(mock => {
      expect(mock).toHaveBeenCalled();
    });
    await screen.findByRole('button', {name: /connect to messaging/i});
    expect(screen.getByRole('button')).toHaveAttribute('aria-disabled', 'true');
  });
});
