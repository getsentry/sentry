import {useCallback, useContext, useEffect, useRef, useState} from 'react';
import {useDebouncedValue} from '@tanstack/react-pacer';
import {useQuery} from '@tanstack/react-query';
import {parseAsString, useQueryStates} from 'nuqs';

import {Container} from '@sentry/scraps/layout';

import * as Layout from 'sentry/components/layouts/thirds';
import {LoadingError} from 'sentry/components/loadingError';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {DEFAULT_DEBOUNCE_DURATION} from 'sentry/constants';
import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {selectJsonWithHeaders} from 'sentry/utils/api/apiOptions';
import {
  parseAsPreprodBuildsDisplay,
  PreprodBuildsDisplay,
} from 'sentry/utils/preprod/preprodBuildsDisplay';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';
import {formatVersion} from 'sentry/utils/versions/formatVersion';
import {ReleaseContext} from 'sentry/views/explore/releases/detail';
import {PreprodBuildsSearchControls} from 'sentry/views/preprod/components/builds/preprodBuildsSearchControls';
import {PreprodBuildsTable} from 'sentry/views/preprod/components/builds/preprodBuildsTable';
import {usePreprodBuildsAnalytics} from 'sentry/views/preprod/hooks/usePreprodBuildsAnalytics';
import type {BuildDetailsApiResponse} from 'sentry/views/preprod/types/buildDetailsTypes';
import {buildDetailsApiOptions} from 'sentry/views/preprod/utils/buildDetailsApiOptions';
import {getUpdatedQueryForDisplay} from 'sentry/views/preprod/utils/installableQueryUtils';

import {PreprodOnboarding} from './preprodOnboarding';

const preprodBuildsQueryParsers = {
  cursor: parseAsString.withDefault(''),
  display: parseAsPreprodBuildsDisplay,
  query: parseAsString.withDefault(''),
};

export default function PreprodBuilds() {
  const organization = useOrganization();
  const releaseContext = useContext(ReleaseContext);
  const projectId = releaseContext.project.id;
  const projectSlug = releaseContext.project.slug;
  const projectPlatform = releaseContext.project.platform;
  const params = useParams<{release: string}>();
  const [{cursor, display: activeDisplay, query: urlSearchQuery}, setQueryParams] =
    useQueryStates(preprodBuildsQueryParsers);

  const [localSearchQuery, setLocalSearchQuery] = useState(urlSearchQuery || '');
  const [debouncedLocalSearchQuery] = useDebouncedValue(localSearchQuery, {
    wait: DEFAULT_DEBOUNCE_DURATION,
  });
  const prevDebouncedRef = useRef(debouncedLocalSearchQuery);

  useEffect(() => {
    // oxlint-disable-next-line react/set-state-in-effect
    setLocalSearchQuery(urlSearchQuery || '');
  }, [urlSearchQuery]);

  useEffect(() => {
    if (debouncedLocalSearchQuery === prevDebouncedRef.current) {
      return;
    }
    prevDebouncedRef.current = debouncedLocalSearchQuery;

    if (debouncedLocalSearchQuery !== (urlSearchQuery || '')) {
      setQueryParams(
        {query: debouncedLocalSearchQuery.trim() || null, cursor: null},
        {history: 'push'}
      );
    }
  }, [debouncedLocalSearchQuery, urlSearchQuery, setQueryParams]);

  const queryParams: Record<string, any> = {per_page: 25};

  if (cursor) {
    queryParams.cursor = cursor;
  }

  // Parse release version (format: "app_id@version+build_number" or "app_id@version")
  // and convert to structured query.
  let releaseQuery = '';
  if (params.release) {
    const [appId, versionPart] = params.release.split('@');
    const buildVersion = versionPart?.split('+')[0];
    if (appId && buildVersion) {
      releaseQuery = `app_id:${appId} build_version:${buildVersion}`;
    }
  }

  const sizeStateFilter =
    activeDisplay === PreprodBuildsDisplay.SIZE ? '!size_state:not_ran' : '';

  // Combine release filter with user search query
  const combinedQuery = [releaseQuery, urlSearchQuery?.trim(), sizeStateFilter]
    .filter(Boolean)
    .join(' ');

  if (combinedQuery) {
    queryParams.query = combinedQuery;
  }

  if (projectId) {
    queryParams.project = projectId;
  }

  const {
    data: buildsResponse,
    isPending: isLoadingBuilds,
    error: buildsError,
    refetch,
  } = useQuery({
    ...buildDetailsApiOptions({organization, queryParams}),
    select: selectJsonWithHeaders,
    enabled: !!projectSlug && !!params.release,
  });

  const handleSearch = (query: string, _state?: {queryIsValid: boolean}) => {
    setLocalSearchQuery(query);
  };

  const handleDisplayChange = useCallback(
    (display: PreprodBuildsDisplay) => {
      setQueryParams(
        {
          cursor: null,
          display,
          query: getUpdatedQueryForDisplay(urlSearchQuery, display) ?? null,
        },
        {history: 'push', clearOnDefault: false}
      );
    },
    [setQueryParams, urlSearchQuery]
  );

  const builds = buildsResponse?.json ?? [];
  const pageLinks = buildsResponse?.headers.Link ?? null;

  const hasSearchQuery = !!urlSearchQuery?.trim();
  const showOnboarding = builds.length === 0 && !hasSearchQuery && !isLoadingBuilds;

  usePreprodBuildsAnalytics({
    builds,
    cursor,
    display: activeDisplay,
    enabled: !!projectSlug && !!params.release,
    error: !!buildsError,
    isLoading: isLoadingBuilds,
    pageSource: 'releases_details_preprod_builds',
    projectCount: 1,
    searchQuery: urlSearchQuery,
  });

  const handleBuildRowClick = useCallback(
    (build: BuildDetailsApiResponse) => {
      trackAnalytics('preprod.builds.release.build_row_clicked', {
        organization,
        project_type: projectPlatform ?? null,
        platform: build.app_info?.platform ?? null,
        build_id: build.id,
        project_slug: projectSlug,
      });
    },
    [organization, projectPlatform, projectSlug]
  );

  return (
    <Layout.Body>
      <Layout.Main width="full">
        <SentryDocumentTitle
          title={t('Preprod Builds - Release %s', formatVersion(params.release))}
          orgSlug={organization.slug}
          projectSlug={projectSlug}
        />
        {buildsError && <LoadingError onRetry={refetch} />}
        <Container paddingBottom="md">
          <PreprodBuildsSearchControls
            initialQuery={localSearchQuery}
            display={activeDisplay}
            projects={[Number(projectId)]}
            onChange={handleSearch}
            onDisplayChange={handleDisplayChange}
          />
        </Container>
        {showOnboarding ? (
          <PreprodOnboarding projectPlatform={projectPlatform || null} />
        ) : (
          <PreprodBuildsTable
            builds={builds}
            display={activeDisplay}
            isLoading={isLoadingBuilds}
            error={buildsError}
            pageLinks={pageLinks}
            organizationSlug={organization.slug}
            onRowClick={handleBuildRowClick}
            hasSearchQuery={hasSearchQuery}
          />
        )}
      </Layout.Main>
    </Layout.Body>
  );
}
