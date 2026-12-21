import {Fragment} from 'react';
import {GitHubIntegrationFixture} from 'sentry-fixture/githubIntegration';
import {GitHubIntegrationProviderFixture} from 'sentry-fixture/githubIntegrationProvider';
import {IntegrationProviderFixture} from 'sentry-fixture/integrationProvider';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {OrganizationIntegrationsFixture} from 'sentry-fixture/organizationIntegrations';

import {BillingConfigFixture} from 'getsentry-test/fixtures/billingConfig';
import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {PlanTier} from 'getsentry-test/planTier';
import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {Button} from '@sentry/scraps/button';
import {GlobalModal} from '@sentry/scraps/modal';
import {TrackingContextProvider} from '@sentry/scraps/trackingContext';

import * as pipelineModal from 'sentry/components/pipeline/modal';

import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';
import {trackGetsentryAnalytics} from 'getsentry/utils/trackGetsentryAnalytics';

import {PostPaymentSetup} from './postPaymentSetup';

jest.mock('getsentry/utils/trackGetsentryAnalytics');

const CHAT_PROVIDERS = [
  {key: 'slack', name: 'Slack'},
  {key: 'discord', name: 'Discord'},
  {key: 'msteams', name: 'Microsoft Teams'},
];

describe('PostPaymentSetup', () => {
  const organization = OrganizationFixture({access: ['org:integrations']});
  const slackIntegration = OrganizationIntegrationsFixture();
  const githubIntegration = GitHubIntegrationFixture();
  const configUrl = `/organizations/${organization.slug}/config/integrations/`;
  const integrationsUrl = `/organizations/${organization.slug}/integrations/`;

  function mockChatIntegrations(integrations: unknown[]) {
    MockApiClient.addMockResponse({
      url: integrationsUrl,
      body: integrations,
      match: [MockApiClient.matchQuery({integrationType: 'messaging'})],
    });
  }

  function mockCodeIntegrations(integrations: unknown[]) {
    MockApiClient.addMockResponse({
      url: integrationsUrl,
      body: integrations,
      match: [MockApiClient.matchQuery({integrationType: 'source_code_management'})],
    });
  }

  /**
   * Stands in for an install's steps: one button that finishes the install.
   */
  function mockPipelineSteps(integration: unknown, onFinish: () => void) {
    jest
      .spyOn(pipelineModal, 'PipelineModal')
      .mockImplementation(({onComplete, closeModal}) => (
        <Button
          onClick={() => {
            onFinish();
            onComplete?.(integration as never);
            closeModal();
          }}
        >
          Finish install
        </Button>
      ));
  }

  beforeEach(() => {
    // The invite card reads the member count from the subscription, and the chat
    // card waits for it and the billing config before it renders its plan gate.
    SubscriptionStore.set(organization.slug, SubscriptionFixture({organization}));
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/billing-config/`,
      body: BillingConfigFixture(PlanTier.AM3),
    });
    CHAT_PROVIDERS.forEach(({key, name}) => {
      MockApiClient.addMockResponse({
        url: configUrl,
        body: {providers: [IntegrationProviderFixture({key, slug: key, name})]},
        match: [MockApiClient.matchQuery({provider_key: key})],
      });
    });
    MockApiClient.addMockResponse({
      url: configUrl,
      body: {providers: [GitHubIntegrationProviderFixture()]},
      match: [(_url, options) => !options.query?.provider_key],
    });
    mockChatIntegrations([]);
    mockCodeIntegrations([]);
  });

  it('connects a chat app from the picker', async () => {
    mockPipelineSteps(slackIntegration, () => mockChatIntegrations([slackIntegration]));
    // One tree, so the modal and the page share a query client as they do in the app.
    render(
      <Fragment>
        <PostPaymentSetup />
        <GlobalModal />
      </Fragment>,
      {organization}
    );

    await userEvent.click(await screen.findByRole('button', {name: 'Connect chat'}));

    expect(
      await screen.findByText('Get alerts where your team works')
    ).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Connect Discord'})).toBeInTheDocument();
    expect(
      screen.getByRole('button', {name: 'Connect Microsoft Teams'})
    ).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Connect Slack'}));
    await userEvent.click(screen.getByRole('button', {name: 'Finish install'}));

    expect(
      await screen.findByRole('button', {name: 'Manage integrations'})
    ).toHaveAttribute('href', `/settings/${organization.slug}/integrations/slack/`);
    expect(screen.getByText('Connected')).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Connect chat'})).not.toBeInTheDocument();
  });

  it('shows a new chat app as connected even if the list fails to reload', async () => {
    mockPipelineSteps(slackIntegration, () =>
      MockApiClient.addMockResponse({
        url: integrationsUrl,
        statusCode: 500,
        body: {},
        match: [MockApiClient.matchQuery({integrationType: 'messaging'})],
      })
    );
    render(
      <Fragment>
        <PostPaymentSetup />
        <GlobalModal />
      </Fragment>,
      {organization}
    );

    await userEvent.click(await screen.findByRole('button', {name: 'Connect chat'}));
    await userEvent.click(await screen.findByRole('button', {name: 'Connect Slack'}));
    await userEvent.click(screen.getByRole('button', {name: 'Finish install'}));

    expect(
      await screen.findByRole('button', {name: 'Manage integrations'})
    ).toHaveAttribute('href', `/settings/${organization.slug}/integrations/slack/`);
  });

  it('shows the Microsoft Teams hand-off in the picker, with a way back', async () => {
    render(
      <Fragment>
        <PostPaymentSetup />
        <GlobalModal />
      </Fragment>,
      {organization}
    );

    await userEvent.click(await screen.findByRole('button', {name: 'Connect chat'}));
    await userEvent.click(
      await screen.findByRole('button', {name: 'Connect Microsoft Teams'})
    );
    expect(
      await screen.findByText('Installing Microsoft Teams Integration')
    ).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Back'}));
    expect(
      await screen.findByText('Get alerts where your team works')
    ).toBeInTheDocument();
  });

  it('connects a code host from its card', async () => {
    mockPipelineSteps(githubIntegration, () => mockCodeIntegrations([githubIntegration]));
    render(
      <Fragment>
        <PostPaymentSetup />
        <GlobalModal />
      </Fragment>,
      {organization}
    );

    await userEvent.click(await screen.findByRole('button', {name: 'Connect code'}));

    expect(await screen.findByText('How we use repository access:')).toBeInTheDocument();
    expect(screen.getByText('Revoke access any time in settings')).toBeInTheDocument();

    await userEvent.click(await screen.findByRole('button', {name: 'Add GitHub'}));
    await userEvent.click(screen.getByRole('button', {name: 'Finish install'}));

    expect(
      await screen.findByRole('button', {name: 'Manage integrations'})
    ).toHaveAttribute('href', `/settings/${organization.slug}/integrations/github/`);
    expect(screen.getByText('Connected')).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Add GitHub'})).not.toBeInTheDocument();
  });

  it('shows what is already connected', async () => {
    mockChatIntegrations([slackIntegration]);
    mockCodeIntegrations([githubIntegration]);
    render(<PostPaymentSetup />, {organization});

    // The cards load separately, so wait for both links, not just the first.
    await waitFor(() =>
      expect(
        screen
          .getAllByRole('button', {name: 'Manage integrations'})
          .map(link => link.getAttribute('href'))
      ).toEqual([
        `/settings/${organization.slug}/integrations/slack/`,
        `/settings/${organization.slug}/integrations/github/`,
      ])
    );
  });

  it('does not let a user without integration access connect anything', async () => {
    render(<PostPaymentSetup />, {organization: OrganizationFixture({access: []})});

    expect(await screen.findByRole('button', {name: 'Connect chat'})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
    expect(await screen.findByRole('button', {name: 'Connect code'})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
  });

  function setTotalMembers(totalMembers: number) {
    SubscriptionStore.set(
      organization.slug,
      SubscriptionFixture({organization, totalMembers})
    );
  }

  it('starts on managing members when the org already has teammates', async () => {
    setTotalMembers(3);
    render(<PostPaymentSetup />, {organization});

    expect(await screen.findByRole('button', {name: 'Manage members'})).toHaveAttribute(
      'href',
      `/settings/${organization.slug}/members/`
    );
    expect(
      screen.queryByRole('button', {name: 'Invite Teammates'})
    ).not.toBeInTheDocument();
  });

  it('waits for the member count before showing the invite card', async () => {
    SubscriptionStore.init();
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/`,
      body: SubscriptionFixture({organization, totalMembers: 3}),
    });
    render(<PostPaymentSetup />, {organization});

    expect(
      screen.queryByRole('button', {name: 'Invite Teammates'})
    ).not.toBeInTheDocument();
    expect(
      await screen.findByRole('button', {name: 'Manage members'})
    ).toBeInTheDocument();
  });

  it('offers to manage members and invite more once teammates are invited', async () => {
    setTotalMembers(1);
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/`,
      body: SubscriptionFixture({organization, totalMembers: 2}),
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/members/me/`,
      body: {orgRoleList: []},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/members/`,
      method: 'POST',
    });
    const inviter = {...organization, access: ['member:write' as const]};
    render(
      <Fragment>
        <PostPaymentSetup />
        <GlobalModal />
      </Fragment>,
      {organization: inviter}
    );

    await userEvent.click(await screen.findByRole('button', {name: 'Invite Teammates'}));
    await userEvent.type(
      await screen.findByRole('combobox', {name: 'Email Addresses'}),
      'teammate@example.com'
    );
    await userEvent.tab();
    await userEvent.click(screen.getByRole('button', {name: 'Send invite'}));

    expect(
      await screen.findByRole('button', {name: 'Manage members', hidden: true})
    ).toHaveAttribute('href', `/settings/${organization.slug}/members/`);
    expect(
      screen.getByRole('button', {name: 'Add another member', hidden: true})
    ).toBeInTheDocument();
  });

  it('sends one click event when a card action is clicked', async () => {
    const trackClick = jest.fn();
    render(
      <TrackingContextProvider value={trackClick}>
        <PostPaymentSetup />
      </TrackingContextProvider>,
      {organization}
    );

    await userEvent.click(await screen.findByRole('button', {name: 'Connect code'}));

    const cardClicks = trackClick.mock.calls.filter(
      ([props]) => props.analyticsEventKey === 'post_payment_setup.card_clicked'
    );
    expect(cardClicks).toHaveLength(1);
    expect(cardClicks[0]![0].analyticsParams).toEqual(
      expect.objectContaining({task: 'code', is_primary: false, card_state: 'todo'})
    );
  });

  it('sends one event when a chat app is picked', async () => {
    mockPipelineSteps(slackIntegration, () => mockChatIntegrations([slackIntegration]));
    const trackClick = jest.fn();
    render(
      <TrackingContextProvider value={trackClick}>
        <PostPaymentSetup />
        <GlobalModal />
      </TrackingContextProvider>,
      {organization}
    );

    await userEvent.click(await screen.findByRole('button', {name: 'Connect chat'}));
    await userEvent.click(await screen.findByRole('button', {name: 'Connect Slack'}));
    const providerClicks = trackClick.mock.calls.filter(
      ([props]) => props.analyticsEventKey === 'post_payment_setup.chat_provider_clicked'
    );
    expect(providerClicks).toHaveLength(1);
    expect(providerClicks[0]![0].analyticsParams).toEqual({provider: 'slack'});
  });

  it('sends one click event when a manage link is clicked', async () => {
    mockCodeIntegrations([githubIntegration]);
    const trackClick = jest.fn();
    render(
      <TrackingContextProvider value={trackClick}>
        <PostPaymentSetup />
      </TrackingContextProvider>,
      {organization}
    );

    await userEvent.click(
      await screen.findByRole('button', {name: 'Manage integrations'})
    );

    const manageClicks = trackClick.mock.calls.filter(
      ([props]) => props.analyticsEventKey === 'post_payment_setup.manage_clicked'
    );
    expect(manageClicks).toHaveLength(1);
    expect(manageClicks[0]![0].analyticsParams).toEqual(
      expect.objectContaining({task: 'code'})
    );
  });

  it("sends one event when a card's Learn more is clicked", async () => {
    render(<PostPaymentSetup />, {organization});

    const learnMoreLinks = await screen.findAllByRole('link', {name: 'Learn more'});
    await userEvent.click(learnMoreLinks[1]!);

    expect(trackGetsentryAnalytics).toHaveBeenCalledTimes(1);
    expect(trackGetsentryAnalytics).toHaveBeenCalledWith(
      'post_payment_setup.learn_more_clicked',
      {organization, task: 'messaging'}
    );
  });
});
