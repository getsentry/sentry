import {GitHubIntegrationProviderFixture} from 'sentry-fixture/githubIntegrationProvider';
import {IntegrationProviderFixture} from 'sentry-fixture/integrationProvider';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {OrganizationIntegrationsFixture} from 'sentry-fixture/organizationIntegrations';
import {UserFixture} from 'sentry-fixture/user';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {ConfigStore} from 'sentry/stores/configStore';
import {OrganizationStore} from 'sentry/stores/organizationStore';

import {InstalledIntegration} from './installedIntegration';

describe('InstalledIntegration', () => {
  const organization = OrganizationFixture();

  const defaultProps = {
    organization,
    integration: OrganizationIntegrationsFixture(),
    provider: GitHubIntegrationProviderFixture(),
    onCheckAgain: jest.fn(),
    onReconnectStart: jest.fn(),
    onReconnected: jest.fn(),
    onInstall: jest.fn(),
    onRemove: jest.fn(),
    onDisable: jest.fn(),
    trackIntegrationAnalytics: jest.fn(),
  };

  beforeEach(() => {
    // The superuser test grants org:superuser through these stores.
    OrganizationStore.reset();
    ConfigStore.set('user', UserFixture());
  });

  it('shows the Configure button normally', () => {
    render(<InstalledIntegration {...defaultProps} />);

    expect(screen.getByRole('button', {name: 'Configure'})).toBeInTheDocument();
  });

  it('hides the Configure button when directEnable aspect is set', () => {
    const provider = GitHubIntegrationProviderFixture({
      metadata: {
        ...GitHubIntegrationProviderFixture().metadata,
        aspects: {directEnable: true},
      },
    });

    render(<InstalledIntegration {...defaultProps} provider={provider} />);

    expect(screen.queryByRole('link', {name: 'Configure'})).not.toBeInTheDocument();
  });

  it('always shows the Uninstall button', () => {
    render(<InstalledIntegration {...defaultProps} />);

    expect(screen.getByRole('button', {name: 'Uninstall'})).toBeInTheDocument();
  });

  it('always shows the Uninstall button when directEnable is set', () => {
    const provider = GitHubIntegrationProviderFixture({
      metadata: {
        ...GitHubIntegrationProviderFixture().metadata,
        aspects: {directEnable: true},
      },
    });

    render(<InstalledIntegration {...defaultProps} provider={provider} />);

    expect(screen.getByRole('button', {name: 'Uninstall'})).toBeInTheDocument();
  });

  it('shows an admin tooltip on the disabled Update Now button', async () => {
    const lowerAccessOrg = OrganizationFixture({access: ['org:read']});

    render(
      <InstalledIntegration
        {...defaultProps}
        organization={lowerAccessOrg}
        requiresUpgrade
      />,
      {organization: lowerAccessOrg}
    );

    const updateButton = screen.getByRole('button', {name: 'Update Now'});
    expect(updateButton).toBeDisabled();

    await userEvent.hover(updateButton);
    expect(
      await screen.findByText(
        'You must be an organization owner, manager or admin to update'
      )
    ).toBeInTheDocument();
  });

  it('does not show the admin tooltip when Update Now is disabled for status', async () => {
    render(
      <InstalledIntegration
        {...defaultProps}
        integration={OrganizationIntegrationsFixture({
          organizationIntegrationStatus: 'disabled',
        })}
        requiresUpgrade
      />
    );

    const updateButton = screen.getByRole('button', {name: 'Update Now'});
    expect(updateButton).toBeDisabled();

    await userEvent.hover(updateButton);
    expect(
      screen.queryByText('You must be an organization owner, manager or admin to update')
    ).not.toBeInTheDocument();
  });

  it('allows superusers to update without the admin tooltip', () => {
    const superuserOrg = OrganizationFixture({access: ['org:read', 'org:superuser']});
    OrganizationStore.onUpdate(superuserOrg, {replace: true});
    ConfigStore.set('user', UserFixture({isSuperuser: true}));

    render(
      <InstalledIntegration
        {...defaultProps}
        organization={superuserOrg}
        requiresUpgrade
      />,
      {organization: superuserOrg}
    );

    expect(screen.getByRole('button', {name: 'Update Now'})).toBeEnabled();
  });

  describe('when the integration is disabled', () => {
    const planetScale = IntegrationProviderFixture({
      key: 'planetscale',
      slug: 'planetscale',
      name: 'PlanetScale for Seer',
    });

    function integrationWithStatus(params: {
      providerKey: string;
      organizationIntegrationStatus?: 'active' | 'disabled';
      status?: 'active' | 'disabled';
    }) {
      return OrganizationIntegrationsFixture({
        id: '42',
        status: params.status ?? 'disabled',
        organizationIntegrationStatus: params.organizationIntegrationStatus ?? 'active',
        provider: {
          ...OrganizationIntegrationsFixture().provider,
          key: params.providerKey,
          slug: params.providerKey,
        },
      });
    }

    it('links to the configure page so a PlanetScale grant can be reconnected', () => {
      render(
        <InstalledIntegration
          {...defaultProps}
          provider={planetScale}
          integration={integrationWithStatus({providerKey: 'planetscale'})}
        />
      );

      expect(screen.getByRole('button', {name: 'Configure'})).toHaveAttribute(
        'href',
        `/settings/${organization.slug}/integrations/planetscale/42/`
      );
    });

    it('keeps Configure disabled for a provider that cannot be reconnected', () => {
      const provider = IntegrationProviderFixture();

      render(
        <InstalledIntegration
          {...defaultProps}
          provider={provider}
          integration={integrationWithStatus({providerKey: provider.key})}
        />
      );

      expect(screen.getByRole('button', {name: 'Configure'})).toHaveAttribute(
        'aria-disabled',
        'true'
      );
    });

    it("keeps Configure disabled when the organization's link is disabled", () => {
      render(
        <InstalledIntegration
          {...defaultProps}
          provider={planetScale}
          integration={integrationWithStatus({
            providerKey: 'planetscale',
            status: 'active',
            organizationIntegrationStatus: 'disabled',
          })}
        />
      );

      expect(screen.getByRole('button', {name: 'Configure'})).toHaveAttribute(
        'aria-disabled',
        'true'
      );
    });

    it('keeps Configure disabled for members who cannot manage integrations', () => {
      const lowerAccessOrg = OrganizationFixture({access: ['org:read']});

      render(
        <InstalledIntegration
          {...defaultProps}
          organization={lowerAccessOrg}
          provider={planetScale}
          integration={integrationWithStatus({providerKey: 'planetscale'})}
        />,
        {organization: lowerAccessOrg}
      );

      expect(screen.getByRole('button', {name: 'Configure'})).toHaveAttribute(
        'aria-disabled',
        'true'
      );
    });
  });
});
