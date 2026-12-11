import {useQueries, useQuery} from '@tanstack/react-query';

import {useScmProviders} from 'sentry/components/onboarding/scm/useScmProviders';
import type {
  Integration,
  IntegrationRepository,
  Repository,
} from 'sentry/types/integrations';
import type {PlatformKey} from 'sentry/types/platform';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {useOrganization} from 'sentry/utils/useOrganization';

interface DetectedPlatform {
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

export interface RepoScan {
  detectedPlatforms: DetectedPlatform[];
  isError: boolean;
  isPending: boolean;
  repository: Repository;
}

export function useChecklistScmData() {
  const organization = useOrganization();
  const providers = useScmProviders();

  const integrationRepos = useQueries({
    queries: providers.activeIntegrations.map(integration =>
      apiOptions.as<{repos: IntegrationRepository[]}>()(
        '/organizations/$organizationIdOrSlug/integrations/$integrationId/repos/',
        {
          path: {organizationIdOrSlug: organization.slug, integrationId: integration.id},
          staleTime: 30_000,
        }
      )
    ),
    combine: results =>
      results.map((result, index): IntegrationRepos => ({
        integration: providers.activeIntegrations[index]!,
        repos: result.data?.repos ?? [],
        isPending: result.isPending,
        isError: result.isError,
      })),
  });

  // Repos already linked to Sentry carry the Sentry ids that platform
  // detection needs; the integration repo lists above only have external ids.
  const linkedReposQuery = useQuery(
    apiOptions.as<Repository[]>()('/organizations/$organizationIdOrSlug/repos/', {
      path: {organizationIdOrSlug: organization.slug},
      query: {status: 'active'},
      staleTime: 30_000,
    })
  );

  const scannableRepos = (linkedReposQuery.data ?? []).filter(repo =>
    SCANNABLE_PROVIDERS.has(repo.provider.id)
  );

  const repoScans = useQueries({
    queries: scannableRepos.map(repo =>
      apiOptions.as<{platforms: DetectedPlatform[]}>()(
        '/organizations/$organizationIdOrSlug/repos/$repoId/platforms/',
        {
          path: {organizationIdOrSlug: organization.slug, repoId: repo.id},
          staleTime: 30_000,
        }
      )
    ),
    combine: results =>
      results.map((result, index): RepoScan => ({
        repository: scannableRepos[index]!,
        detectedPlatforms: result.data?.platforms ?? [],
        isPending: result.isPending,
        isError: result.isError,
      })),
  });

  return {
    providers,
    integrationRepos,
    linkedRepos: {
      repos: linkedReposQuery.data ?? [],
      scannableCount: scannableRepos.length,
      isPending: linkedReposQuery.isPending,
      isError: linkedReposQuery.isError,
    },
    repoScans,
  };
}
