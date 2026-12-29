import {GitHubIntegrationProviderFixture} from 'sentry-fixture/githubIntegrationProvider';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {OrganizationIntegrationsFixture} from 'sentry-fixture/organizationIntegrations';

import {renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import type {OrganizationIntegration} from 'sentry/types/integrations';

import {useScmMessagingProviders} from './useScmMessagingProviders';

const organization = OrganizationFixture();

function mockProviders() {
  ['slack', 'discord', 'msteams'].forEach(key => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/config/integrations/`,
      body: {providers: [GitHubIntegrationProviderFixture({key})]},
      match: [MockApiClient.matchQuery({provider_key: key})],
    });
  });
}

function mockIntegrations(body: OrganizationIntegration[]) {
  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/integrations/`,
    body,
    match: [MockApiClient.matchQuery({integrationType: 'messaging'})],
  });
}

describe('useScmMessagingProviders', () => {
  it('lists each provider in order, with no active integration', async () => {
    mockProviders();
    mockIntegrations([]);

    const {result} = renderHookWithProviders(useScmMessagingProviders, {organization});

    await waitFor(() => expect(result.current.isPending).toBe(false));
    expect(result.current.providers.map(p => p.providerKey)).toEqual([
      'slack',
      'discord',
      'msteams',
    ]);
    expect(result.current.activeIntegration).toBeUndefined();
  });

  it('returns the active integration and skips a disabled one', async () => {
    mockProviders();
    const disabled = OrganizationIntegrationsFixture({
      id: '1',
      status: 'disabled',
      organizationIntegrationStatus: 'active',
    });
    const active = OrganizationIntegrationsFixture({
      id: '2',
      status: 'active',
      organizationIntegrationStatus: 'active',
    });
    mockIntegrations([disabled, active]);

    const {result} = renderHookWithProviders(useScmMessagingProviders, {organization});

    await waitFor(() => expect(result.current.isPending).toBe(false));
    expect(result.current.activeIntegration?.id).toBe('2');
  });
});
