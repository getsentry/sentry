import {skipToken, useQueries, useQuery} from '@tanstack/react-query';

import {useScmProviders} from 'sentry/components/onboarding/scm/useScmProviders';
import type {
  Integration,
  IntegrationRepository,
  Repository,
} from 'sentry/types/integrations';
import type {PlatformKey} from 'sentry/types/platform';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {useOrganization} from 'sentry/utils/useOrganization';

export interface DetectedPlatform {
  bytes: number;
  confidence: string;
  language: string;
  platform: PlatformKey;
  priority: number;
}

// Platform detection reads repo contents through the provider API, which only
// these providers support.
const SCANNABLE_PROVIDERS = new Set([
  'integrations:github',
  'integrations:cursor_origin',
]);

export interface IntegrationRepos {
  integration: Integration;
  isError: boolean;
  isPending: boolean;
  repos: IntegrationRepository[];
}

export interface RepoSelection {
  identifier: string;
  integrationId: string;
}

/**
 * The scan state of the one selected repo. Detection needs the Sentry
 * repository for it, which only exists once the repo is linked to Sentry.
 */
export type SelectedRepoScan =
  | {status: 'none'}
  | {repo: IntegrationRepository; status: 'unsupported-provider'}
  | {repo: IntegrationRepository; status: 'looking-up'}
  | {repo: IntegrationRepository; status: 'lookup-failed'}
  | {repo: IntegrationRepository; status: 'not-linked'}
  | {repo: IntegrationRepository; repository: Repository; status: 'scanning'}
  | {repo: IntegrationRepository; repository: Repository; status: 'scan-failed'}
  | {
      detectedPlatforms: DetectedPlatform[];
      repo: IntegrationRepository;
      repository: Repository;
      status: 'scanned';
    };

export function useChecklistScmData({
  providerKey,
  selection,
}: {
  providerKey: string | null;
  selection: RepoSelection | null;
}) {
  const organization = useOrganization();
  const providers = useScmProviders();

  // A provider can be installed more than once, e.g. for several GitHub orgs.
  const providerIntegrations = providers.activeIntegrations.filter(
    integration => integration.provider.key === providerKey
  );
  const integrationRepoResults = useQueries({
    queries: providerIntegrations.map(integration =>
      apiOptions.as<{repos: IntegrationRepository[]}>()(
        '/organizations/$organizationIdOrSlug/integrations/$integrationId/repos/',
        {
          path: {organizationIdOrSlug: organization.slug, integrationId: integration.id},
          staleTime: 30_000,
        }
      )
    ),
  });
  const integrationRepos = providerIntegrations.map(
    (integration, index): IntegrationRepos => {
      const result = integrationRepoResults[index];
      return {
        integration,
        repos: result?.data?.repos ?? [],
        isPending: result?.isPending ?? true,
        isError: result?.isError ?? false,
      };
    }
  );

  const selectedEntry = selection
    ? integrationRepos.find(entry => entry.integration.id === selection.integrationId)
    : undefined;
  const selectedRepo = selectedEntry?.repos.find(
    repo => repo.identifier === selection?.identifier
  );
  const canScan =
    !!selectedEntry &&
    SCANNABLE_PROVIDERS.has(`integrations:${selectedEntry.integration.provider.key}`);

  // A targeted lookup by identifier avoids paging through every linked repo.
  // externalId is the stable match: name and identifier differ across providers.
  const lookupQuery = useQuery(
    apiOptions.as<Repository[]>()('/organizations/$organizationIdOrSlug/repos/', {
      path:
        selectedEntry && selectedRepo && canScan
          ? {organizationIdOrSlug: organization.slug}
          : skipToken,
      query: {
        status: 'active',
        integration_id: selectedEntry?.integration.id,
        query: selectedRepo?.identifier,
      },
      staleTime: 30_000,
    })
  );
  const repository = lookupQuery.data?.find(
    repo => repo.externalId === selectedRepo?.externalId
  );

  const scanQuery = useQuery(
    apiOptions.as<{platforms: DetectedPlatform[]}>()(
      '/organizations/$organizationIdOrSlug/repos/$repoId/platforms/',
      {
        path: repository
          ? {organizationIdOrSlug: organization.slug, repoId: repository.id}
          : skipToken,
        staleTime: 30_000,
      }
    )
  );

  return {
    providers,
    integrationRepos,
    selectedScan: getSelectedScan({
      selectedRepo,
      canScan,
      lookup: lookupQuery,
      repository,
      scan: scanQuery,
    }),
  };
}

function getSelectedScan({
  canScan,
  lookup,
  repository,
  scan,
  selectedRepo,
}: {
  canScan: boolean;
  lookup: {isError: boolean; isPending: boolean};
  repository: Repository | undefined;
  scan: {
    data: {platforms: DetectedPlatform[]} | undefined;
    isError: boolean;
    isPending: boolean;
  };
  selectedRepo: IntegrationRepository | undefined;
}): SelectedRepoScan {
  if (!selectedRepo) {
    return {status: 'none'};
  }
  if (!canScan) {
    return {status: 'unsupported-provider', repo: selectedRepo};
  }
  if (lookup.isPending) {
    return {status: 'looking-up', repo: selectedRepo};
  }
  if (lookup.isError) {
    return {status: 'lookup-failed', repo: selectedRepo};
  }
  if (!repository) {
    return {status: 'not-linked', repo: selectedRepo};
  }
  if (scan.isError) {
    return {status: 'scan-failed', repo: selectedRepo, repository};
  }
  if (scan.isPending || !scan.data) {
    return {status: 'scanning', repo: selectedRepo, repository};
  }
  return {
    status: 'scanned',
    repo: selectedRepo,
    repository,
    detectedPlatforms: scan.data.platforms,
  };
}
