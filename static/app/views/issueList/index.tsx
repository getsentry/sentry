import {useEffect} from 'react';
import {createLoader, parseAsString} from 'nuqs';

import {AnalyticsArea} from 'sentry/components/analyticsArea';
import {NotFound} from 'sentry/components/errors/notFound';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {NoAccess} from 'sentry/components/noAccess';
import {NoProjectMessage} from 'sentry/components/noProjectMessage';
import {DATE_TIME_KEYS, URL_PARAM} from 'sentry/components/pageFilters/constants';
import {PageFiltersContainer} from 'sentry/components/pageFilters/container';
import {AiQueryProvider} from 'sentry/components/searchQueryBuilder/askSeerCombobox/aiQueryContext';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t} from 'sentry/locale';
import {useRouteAnalyticsHookSetup} from 'sentry/utils/routeAnalytics/useRouteAnalyticsHookSetup';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import * as qs from 'sentry/utils/url/qs';
import {useNavigate} from 'sentry/utils/useNavigate';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';
import {usePrevious} from 'sentry/utils/usePrevious';
import {useUpdateGroupSearchViewLastVisited} from 'sentry/views/navigation/secondary/sections/issues/issueViews/useUpdateGroupSearchViewLastVisited';

import {getIssueViewQueryParams} from './issueViews/getIssueViewQueryParams';
import {useSelectedGroupSearchView} from './issueViews/useSelectedGroupSeachView';
import type {GroupSearchView} from './types';

type Props = {children: React.ReactNode; title?: string};

function useUpdateViewLastVisited({view}: {view: GroupSearchView | undefined}) {
  const {mutate: updateViewLastVisited} = useUpdateGroupSearchViewLastVisited();

  useEffect(() => {
    if (view?.id) {
      updateViewLastVisited({viewId: view.id});
    }
  }, [view?.id, updateViewLastVisited]);
}

const loadViewOverrideParams = createLoader(
  Object.fromEntries(
    [URL_PARAM.PROJECT, URL_PARAM.ENVIRONMENT, ...DATE_TIME_KEYS, 'sort'].map(key => [
      key,
      parseAsString,
    ])
  )
);

// If loading `/issues/views/:viewId/` without any query params, append the
// ones from the view to the URL. It's important that we only do this when
// necessary because the URL params are used to override the view data.
function useHydrateIssueViewQueryParams({view}: {view: GroupSearchView | undefined}) {
  const organization = useOrganization();
  const navigate = useNavigate();
  const previousViewData = usePrevious(view);

  useEffect(() => {
    if (
      view &&
      !Object.values(loadViewOverrideParams(window.location.search)).some(Boolean)
    ) {
      navigate(
        normalizeUrl({
          pathname: `/organizations/${organization.slug}/issues/views/${view.id}/`,
          query: {
            ...getIssueViewQueryParams({view}),
            ...qs.parse(window.location.search),
          },
        }),
        {replace: true}
      );
    }
    // oxlint-disable-next-line react/exhaustive-effect-dependencies
  }, [view, previousViewData, navigate, organization.slug]);
}

function StreamWrapper({children}: Props) {
  const organization = useOrganization();
  useRouteAnalyticsHookSetup();
  const {viewId} = useParams<{orgId?: string; viewId?: string}>();
  const onIssuesFeed = !viewId;

  return (
    <PageFiltersContainer
      skipLoadLastUsed={!onIssuesFeed}
      disablePersistence={!onIssuesFeed}
      skipInitializeUrlParams={!onIssuesFeed}
    >
      <NoProjectMessage organization={organization}>{children}</NoProjectMessage>
    </PageFiltersContainer>
  );
}

function IssueViewWrapper({children}: Props) {
  const organization = useOrganization();
  const {data: groupSearchView, isLoading, isError} = useSelectedGroupSearchView();
  useUpdateViewLastVisited({view: groupSearchView});
  useHydrateIssueViewQueryParams({view: groupSearchView});

  if (isLoading) {
    return <LoadingIndicator />;
  }

  if (isError) {
    return <NotFound />;
  }

  if (groupSearchView) {
    return (
      <SentryDocumentTitle title={groupSearchView.name} orgSlug={organization.slug}>
        <StreamWrapper>{children}</StreamWrapper>
      </SentryDocumentTitle>
    );
  }

  return <StreamWrapper>{children}</StreamWrapper>;
}

export function IssueListContainer({children, title = t('Issues')}: Props) {
  const organization = useOrganization();
  const canReadIssues = organization.access.some(scope =>
    ['event:read', 'event:write', 'event:admin'].includes(scope)
  );

  return (
    <SentryDocumentTitle title={title} orgSlug={organization.slug}>
      {canReadIssues ? (
        <AnalyticsArea name="issue_list">
          <AiQueryProvider strategy="Issues">
            <IssueViewWrapper>{children}</IssueViewWrapper>
          </AiQueryProvider>
        </AnalyticsArea>
      ) : (
        <NoAccess />
      )}
    </SentryDocumentTitle>
  );
}
