import {useMemo} from 'react';
import {skipToken, useQuery} from '@tanstack/react-query';

import type {Repository} from 'sentry/types/integrations';
import type {PlatformKey} from 'sentry/types/platform';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {useOrganization} from 'sentry/utils/useOrganization';

export interface DetectedPlatform {
  bytes: number;
  confidence: string;
  language: string;
  platform: PlatformKey;
  priority: number;
  /**
   * Repo-relative folders where the framework was found, "" for the repo root.
   * Absent from scans that predate folder detection.
   */
  paths?: string[];
}

interface PlatformDetectionResponse {
  platforms: DetectedPlatform[];
}

// Detection reads repo contents through the provider API, which only these
// providers support.
export const PLATFORM_DETECTION_PROVIDERS = [
  'integrations:github',
  'integrations:cursor_origin',
];

const EMPTY_PLATFORMS: DetectedPlatform[] = [];

/**
 * Detection always adds a bare-language entry (e.g. `javascript`, medium
 * confidence) next to the frameworks it found for that language. Offering both
 * "React" and "JavaScript" makes people pick between two answers for the same
 * code, so the generic entry is kept only when no framework matched.
 */
function dropShadowedFallbacks(platforms: DetectedPlatform[]): DetectedPlatform[] {
  const frameworkLanguages = new Set(
    platforms.filter(p => p.confidence === 'high').map(p => p.language)
  );
  return platforms.filter(
    p => p.confidence !== 'medium' || !frameworkLanguages.has(p.language)
  );
}

export function useScmPlatformDetection(repository: Repository | undefined) {
  const organization = useOrganization();
  const repoId = repository?.id;
  const isSupported = PLATFORM_DETECTION_PROVIDERS.includes(
    repository?.provider.id ?? ''
  );
  // Empty id means we have an optimistic repo from useScmRepoSelection;
  // the resolved repo with a real id arrives via a subsequent onSelect
  // call. The query can only fetch once we have a real id.
  const canFetch = !!(repoId && isSupported);

  const query = useQuery(
    apiOptions.as<PlatformDetectionResponse>()(
      '/organizations/$organizationIdOrSlug/repos/$repoId/platforms/',
      {
        path: canFetch ? {organizationIdOrSlug: organization.slug, repoId} : skipToken,
        staleTime: 30_000,
      }
    )
  );

  const rawPlatforms = query.data?.platforms;
  const detectedPlatforms = useMemo(
    () => (rawPlatforms ? dropShadowedFallbacks(rawPlatforms) : EMPTY_PLATFORMS),
    [rawPlatforms]
  );

  return {
    detectedPlatforms,
    // A supported repo without a result yet is loading, including the
    // optimistic phase before the real id resolves (so the platform step shows
    // a spinner rather than flashing the manual picker) and the skipToken→
    // enabled gap before `query.isLoading` flips. Unsupported providers or no
    // repo report false. State owners drop a stale optimistic repo (empty id)
    // on load so a refresh mid-resolution can't strand this as a permanent
    // spinner.
    isPending: !!repository && isSupported && !query.data && !query.isError,
    isError: query.isError,
  };
}
