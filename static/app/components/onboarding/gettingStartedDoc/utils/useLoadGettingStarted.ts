import {useEffect, useState} from 'react';
import * as Sentry from '@sentry/react';
import {useQuery} from '@tanstack/react-query';

import type {Docs} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {
  featureFlagOnboardingPlatforms,
  feedbackOnboardingPlatforms,
  replayPlatforms,
  withLoggingOnboarding,
  withMetricsOnboarding,
  withPerformanceOnboarding,
} from 'sentry/data/platformCategories';
import type {Organization} from 'sentry/types/organization';
import type {PlatformIntegration, Project, ProjectKey} from 'sentry/types/project';
import {projectKeysApiOptions} from 'sentry/utils/projectKeys';

type Props = {
  orgSlug: Organization['slug'];
  platform: PlatformIntegration;
  productType?:
    | 'feedback'
    | 'replay'
    | 'performance'
    | 'featureFlags'
    | 'logs'
    | 'metrics';
  projSlug?: Project['slug'];
};

export function useLoadGettingStarted({
  platform,
  productType,
  orgSlug,
  projSlug,
}: Props): {
  docs: Docs<any> | null;
  dsn: ProjectKey['dsn'] | undefined;
  isError: boolean;
  isLoading: boolean;
  projectKeyId: Project['id'] | undefined;
  refetch: () => void;
} {
  const [module, setModule] = useState<undefined | 'none' | {docs: Docs<any>}>(undefined);

  const projectKeys = useQuery({
    ...projectKeysApiOptions({orgSlug, projSlug}),
    staleTime: Infinity,
    retry: false,
  });

  useEffect(() => {
    async function getGettingStartedDoc() {
      if (
        platform.deprecated ||
        platform.id === 'other' ||
        (productType === 'replay' && !replayPlatforms.includes(platform.id)) ||
        (productType === 'performance' && !withPerformanceOnboarding.has(platform.id)) ||
        (productType === 'logs' && !withLoggingOnboarding.has(platform.id)) ||
        (productType === 'feedback' &&
          !feedbackOnboardingPlatforms.includes(platform.id)) ||
        (productType === 'featureFlags' &&
          !featureFlagOnboardingPlatforms.includes(platform.id)) ||
        (productType === 'metrics' && !withMetricsOnboarding.has(platform.id))
      ) {
        setModule('none');
        return;
      }

      try {
        // Naming the entry file keeps the generated import map to one key per
        // platform instead of one per file under gettingStartedDocs.
        // oxlint-disable-next-line react/todo
        const mod = await import(
          /* webpackInclude: /\/index\.tsx$/ */
          /* webpackExclude: /\.spec\./ */
          `sentry/gettingStartedDocs/${platform.id}/index.tsx`
        );
        setModule(mod);
      } catch (err) {
        setModule('none');
        Sentry.captureException(err);
      }
    }

    getGettingStartedDoc();

    return () => {
      setModule(undefined);
    };
  }, [platform.id, platform.deprecated, productType]);

  return {
    refetch: projectKeys.refetch,
    isLoading: projectKeys.isPending || module === undefined,
    isError: projectKeys.isError,
    docs: module === 'none' ? null : (module?.docs ?? null),
    dsn: projectKeys.data?.[0]?.dsn,
    projectKeyId: projectKeys.data?.[0]?.id,
  };
}
