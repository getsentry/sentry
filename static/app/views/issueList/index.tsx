import {useEffect} from 'react';
import {useLocation, useNavigate} from 'react-router';
import {createLoader} from 'nuqs';

import {AnalyticsArea} from 'sentry/components/analyticsArea';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {NoAccess} from 'sentry/components/noAccess';
import {NoProjectMessage} from 'sentry/components/noProjectMessage';
import {DATE_TIME_KEYS, URL_PARAM} from 'sentry/components/pageFilters/constants';
import {PageFiltersContainer} from 'sentry/components/pageFilters/container';
import {AiQueryProvider} from 'sentry/components/searchQueryBuilder/askSeerCombobox/aiQueryContext';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t} from 'sentry/locale';
import {useRouteAnalyticsHookSetup} from 'sentry/utils/routeAnalytics/useRouteAnalyticsHookSetup';
import {parseAsStringArray} from 'sentry/utils/url/parseAsStringArray';
import * as qs from 'sentry/utils/url/qs';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';
import {useUpdateGroupSearchViewLastVisited} from 'sentry/views/navigation/secondary/sections/issues/issueViews/useUpdateGroupSearchViewLastVisited';
import {NotFoundPage} from 'sentry/views/notFoundPage';

import {makeIssueViewLocation} from './issueViews/getIssueViewQueryParams';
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
      parseAsStringArray,
    ])
  )
);

// If loading `/issues/views/:viewId/` without any query params, append the
// ones from the view to the URL. It's important that we only do this when
// necessary because the URL params are used to override the view data.
function useHydrateIssueViewQueryParams({view}: {view: GroupSearchView | undefined}) {
  const organization = useOrganization();
  const navigate = useNavigate();
  const {search} = useLocation();

  useEffect(() => {
    if (
      view &&
      !Object.values(loadViewOverrideParams(search)).some(values => values.length > 0)
    ) {
      navigate(
        makeIssueViewLocation({
          orgSlug: organization.slug,
          view,
          queryOverrides: qs.parse(search),
        }),
        {replace: true}
      );
    }
  }, [view, search, navigate, organization.slug]);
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
    return (
      <NotFoundPage
        title={t('Unknown View')}
        parent={t('Views')}
        returnTo={{
          label: t('Go to views'),
          to: `/organizations/${organization.slug}/issues/views/`,
        }}
      />
    );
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
