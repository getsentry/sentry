import {QueryClient} from '@tanstack/react-query';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {OrganizationIntegrationsFixture} from 'sentry-fixture/organizationIntegrations';

import type {OrganizationIntegration} from 'sentry/types/integrations';
import {apiOptions} from 'sentry/utils/api/apiOptions';

import {addInstalledIntegration} from './addInstalledIntegration';

describe('addInstalledIntegration', () => {
  const organization = OrganizationFixture();
  const slack = OrganizationIntegrationsFixture();

  function listKey(query: Record<string, string>) {
    return apiOptions.as<OrganizationIntegration[]>()(
      '/organizations/$organizationIdOrSlug/integrations/',
      {path: {organizationIdOrSlug: organization.slug}, query, staleTime: 0}
    ).queryKey;
  }

  function setList(
    queryClient: QueryClient,
    query: Record<string, string>,
    json: OrganizationIntegration[]
  ) {
    queryClient.setQueryData(listKey(query), {headers: {}, json});
  }

  function getList(queryClient: QueryClient, query: Record<string, string>) {
    return queryClient.getQueryData(listKey(query))?.json;
  }

  it('adds the integration only to the lists that should hold it', () => {
    const queryClient = new QueryClient();
    setList(queryClient, {integrationType: 'messaging'}, []);
    setList(queryClient, {provider_key: 'github'}, []);
    setList(queryClient, {features: 'codeowners'}, []);

    addInstalledIntegration({
      integration: slack,
      integrationType: 'messaging',
      organization,
      queryClient,
    });

    expect(getList(queryClient, {integrationType: 'messaging'})).toEqual([slack]);
    expect(getList(queryClient, {provider_key: 'github'})).toEqual([]);
    expect(getList(queryClient, {features: 'codeowners'})).toEqual([]);
  });

  it('replaces the old entry of a reinstalled integration', () => {
    const queryClient = new QueryClient();
    setList(queryClient, {integrationType: 'messaging'}, [
      {...slack, organizationIntegrationStatus: 'disabled'},
    ]);

    addInstalledIntegration({
      integration: slack,
      integrationType: 'messaging',
      organization,
      queryClient,
    });

    expect(getList(queryClient, {integrationType: 'messaging'})).toEqual([slack]);
  });
});
