import {Fragment, useCallback, useEffect, useEffectEvent, useMemo} from 'react';
import {useQuery, useQueryClient} from '@tanstack/react-query';

import {Container} from '@sentry/scraps/layout';
import {Pagination, type CursorHandler} from '@sentry/scraps/pagination';
import {Table} from '@sentry/scraps/table';

import type {AssignableEntity} from 'sentry/components/assigneeSelectorDropdown';
import {EmptyStateWarning} from 'sentry/components/emptyStateWarning';
import {LoadingError} from 'sentry/components/loadingError';
import {Panel} from 'sentry/components/panels/panel';
import {PanelBody} from 'sentry/components/panels/panelBody';
import {parseSearch} from 'sentry/components/searchSyntax/parser';
import {Token} from 'sentry/components/searchSyntax/tokens';
import {treeResultLocator} from 'sentry/components/searchSyntax/utils';
import {
  DEFAULT_STREAM_GROUP_STATS_PERIOD,
  LoadingStreamGroup,
  StreamGroup,
} from 'sentry/components/stream/group';
import {
  StreamGroupTable,
  useStreamGroupColumns,
  type StreamGroupTableBorder,
} from 'sentry/components/stream/groupColumns';
import {t} from 'sentry/locale';
import type {Group, PriorityLevel} from 'sentry/types/group';
import {apiOptions, selectJsonWithHeaders} from 'sentry/utils/api/apiOptions';
import {useProjectMembersQueryOptions} from 'sentry/utils/members/projectMembers';
import {indexMembersByProject} from 'sentry/utils/members/shared';
import {getPaginationProps} from 'sentry/utils/pagination';
import {isRetryableRequestError} from 'sentry/utils/queryClientConfig';
import {getRequestErrorUserMessage} from 'sentry/utils/requestError/getRequestErrorUserMessage';
import {useLocation} from 'sentry/utils/useLocation';
import {useNavigate} from 'sentry/utils/useNavigate';
import {useOrganization} from 'sentry/utils/useOrganization';

import {GroupListHeader} from './groupListHeader';

export type GroupListColumn =
  | 'graph'
  | 'event'
  | 'users'
  | 'priority'
  | 'assignee'
  | 'assigneeAvatar'
  | 'firstSeen'
  | 'lastSeen';

export type GroupListProps = {
  /**
   * Number of placeholder rows to show during loading
   */
  numPlaceholderRows: number;
  queryParams: Record<string, number | string | string[] | undefined | null>;
  border?: StreamGroupTableBorder;
  canSelectGroups?: boolean;
  /**
   * Defaults to path '/organizations/$organizationIdOrSlug/issues/'
   */
  endpoint?:
    | {path: '/organizations/$organizationIdOrSlug/issues/'}
    | {
        path: '/organizations/$organizationIdOrSlug/releases/$version/resolved/';
        version: string;
      };
  onFetchSuccess?: (
    groupListState: State,
    onCursor: (cursor: string | undefined, pageDiff: -1 | 1) => void
  ) => void;
  /**
   * Use `query` within `queryParams` for passing the parameter to the endpoint
   */
  query?: string;
  queryFilterDescription?: string;
  renderEmptyMessage?: () => React.ReactNode;
  // where the group list is rendered
  source?: string;
  staleTime?: number;
  useFilteredStats?: boolean;
  withChart?: boolean;
  withColumns?: GroupListColumn[];
  withHeader?: boolean;
  withPagination?: boolean;
};

type State = {
  error: boolean;
  errorData: {detail: string} | null;
  groups: Group[];
  loading: boolean;
  pageLinks: string | null;
  memberList?: ReturnType<typeof indexMembersByProject>;
};

const DEFAULT_COLUMNS: GroupListColumn[] = [
  'firstSeen',
  'lastSeen',
  'graph',
  'event',
  'users',
  'assignee',
];

export function GroupList({
  queryParams,
  endpoint = {path: '/organizations/$organizationIdOrSlug/issues/'},
  onFetchSuccess,
  border = 'full',
  renderEmptyMessage,
  queryFilterDescription,
  source,
  staleTime = 0,
  query,
  numPlaceholderRows,
  withColumns = DEFAULT_COLUMNS,
  withChart = true,
  withPagination = true,
  canSelectGroups = true,
  useFilteredStats = true,
  withHeader = true,
}: GroupListProps) {
  const organization = useOrganization();
  const location = useLocation();
  const navigate = useNavigate();

  const {data: memberList} = useQuery({
    ...useProjectMembersQueryOptions(),
    select: resp => indexMembersByProject(resp.json),
  });

  const getQueryParams = useCallback(() => {
    const queryParamsFromLocation = {...location.query};
    queryParamsFromLocation.limit = '50';
    queryParamsFromLocation.sort = 'new';
    queryParamsFromLocation.query = query;

    return queryParamsFromLocation;
  }, [location.query, query]);

  const computedQueryParams = useMemo(
    () => queryParams ?? getQueryParams(),
    [getQueryParams, queryParams]
  );

  const handleCursorChange = useCallback(
    (cursor: string | undefined, pageDiff: -1 | 1) => {
      const {pathname: path, query: queryParam} = location;
      // oxlint-disable-next-line unicorn/prefer-math-trunc -- Missing and empty query parameters must reach the NaN fallback.
      const queryPageInt = parseInt(String(queryParam.page), 10);
      let nextPage: number | undefined = isNaN(queryPageInt)
        ? pageDiff
        : queryPageInt + pageDiff;

      // unset cursor and page when we navigate back to the first page
      // also reset cursor if somehow the previous button is enabled on
      // first page and user attempts to go backwards
      if (nextPage <= 0) {
        cursor = undefined;
        nextPage = undefined;
      }

      navigate({pathname: path, query: {...queryParam, cursor, page: nextPage}});
    },
    [location, navigate]
  );

  const parsedQuery = useMemo(
    () => parseSearch(String(computedQueryParams.query ?? '')),
    [computedQueryParams.query]
  );

  // Issues API does not support AND/OR statements. The endpoint rejects them
  // with a 400, so skipping the request spares a round trip we know will fail.
  const hasLogicBoolean = useMemo(
    () =>
      parsedQuery
        ? treeResultLocator({
            tree: parsedQuery,
            noResultValue: false,
            visitorTest: ({token, returnResult}) => {
              return token.type === Token.LOGIC_BOOLEAN ? returnResult(true) : null;
            },
          })
        : false,
    [parsedQuery]
  );

  const queryClient = useQueryClient();

  const {columns} = useStreamGroupColumns({
    canSelect: canSelectGroups,
    displayReprocessingLayout: false,
    withChart,
    withColumns,
  });

  const issuesQueryOptions =
    endpoint.path === '/organizations/$organizationIdOrSlug/issues/'
      ? apiOptions.as<Group[]>()(endpoint.path, {
          path: {organizationIdOrSlug: organization.slug},
          query: computedQueryParams,
          staleTime,
        })
      : apiOptions.as<Group[]>()(endpoint.path, {
          path: {organizationIdOrSlug: organization.slug, version: endpoint.version},
          query: computedQueryParams,
          staleTime,
        });
  const {
    data,
    dataUpdatedAt,
    error,
    isPending,
    isError: isQueryError,
    isSuccess: isQuerySuccess,
    refetch,
  } = useQuery({
    ...issuesQueryOptions,
    select: selectJsonWithHeaders,
    enabled: !hasLogicBoolean,
  });
  const groupsData = data?.json;

  const updateQueryCacheAssigneeChange = (
    groupId: string,
    newAssignee: AssignableEntity | null
  ) => {
    queryClient.setQueryData(issuesQueryOptions.queryKey, prevData =>
      prevData
        ? {
            ...prevData,
            json: prevData.json.map(group => {
              if (group.id === groupId) {
                return {
                  ...group,
                  assignedTo: newAssignee
                    ? {
                        id: newAssignee.id,
                        name: newAssignee.assignee.name,
                        type: newAssignee.type,
                      }
                    : null,
                };
              }
              return group;
            }),
          }
        : prevData
    );
  };

  const updateQueryCachePriorityChange = (
    groupId: string,
    newPriority: PriorityLevel
  ) => {
    queryClient.setQueryData(issuesQueryOptions.queryKey, prevData =>
      prevData
        ? {
            ...prevData,
            json: prevData.json.map(group => {
              if (group.id === groupId) {
                return {...group, priority: newPriority};
              }
              return group;
            }),
          }
        : prevData
    );
  };

  const pageLinks = data?.headers.Link ?? null;
  const groups = groupsData ?? [];
  const hasError = hasLogicBoolean || isQueryError;
  const loading = !hasLogicBoolean && isPending;

  const notifyFetchSuccess = useEffectEvent((cursorHandler: CursorHandler) => {
    onFetchSuccess?.(
      {
        error: false,
        errorData: null,
        groups: groupsData ?? [],
        loading: false,
        pageLinks,
        memberList,
      },
      cursorHandler
    );
  });

  useEffect(() => {
    if (isQuerySuccess) {
      notifyFetchSuccess(handleCursorChange);
    }
  }, [
    isQuerySuccess,
    // External pagination controls must receive a handler for the current URL.
    handleCursorChange,
    // Sometimes data is already cached, so we need to include this in order to
    // trigger onFetchSuccess when new data is shown
    // oxlint-disable-next-line react/exhaustive-effect-dependencies
    dataUpdatedAt,
  ]);

  if (hasError) {
    // A retry only helps a failure that could land differently next time. The
    // query here is fixed, so a boolean one the endpoint never accepts and a
    // client error it already rejected both fail the same way on every press.
    return hasLogicBoolean ? (
      <LoadingError message={t('Search queries with AND or OR are not supported.')} />
    ) : (
      <LoadingError
        message={getRequestErrorUserMessage(error, t('There was an error loading data.'))}
        onRetry={isRetryableRequestError(error) ? refetch : undefined}
      />
    );
  }

  if (!loading && groups.length === 0) {
    if (typeof renderEmptyMessage === 'function') {
      return renderEmptyMessage();
    }
    const emptyStateWarning = (
      <EmptyStateWarning>
        <p>{t("There don't seem to be any events fitting the query.")}</p>
      </EmptyStateWarning>
    );

    return border === 'full' ? (
      <Panel>
        <PanelBody>{emptyStateWarning}</PanelBody>
      </Panel>
    ) : (
      <Container borderTopColor={border === 'top' ? 'primary' : undefined}>
        {emptyStateWarning}
      </Container>
    );
  }

  const statsPeriod =
    computedQueryParams?.groupStatsPeriod === 'auto'
      ? computedQueryParams?.groupStatsPeriod
      : DEFAULT_STREAM_GROUP_STATS_PERIOD;

  return (
    <Fragment>
      <StreamGroupTable border={border} columns={columns}>
        {withHeader && <GroupListHeader columns={columns} square={border !== 'full'} />}
        <Table.Body>
          {loading
            ? Array.from({length: numPlaceholderRows}, (_, i) => (
                <LoadingStreamGroup
                  key={i}
                  canSelect={canSelectGroups}
                  withChart={withChart}
                  withColumns={withColumns}
                />
              ))
            : groups.map(group => {
                const members = memberList?.get(group.project.slug);

                return (
                  <StreamGroup
                    key={group.id}
                    group={group}
                    canSelect={canSelectGroups}
                    withChart={withChart}
                    withColumns={withColumns}
                    memberList={members}
                    useFilteredStats={useFilteredStats}
                    statsPeriod={statsPeriod}
                    queryFilterDescription={queryFilterDescription}
                    source={source}
                    query={query}
                    onAssigneeChange={newAssignee =>
                      updateQueryCacheAssigneeChange(group.id, newAssignee)
                    }
                    onPriorityChange={newPriority =>
                      updateQueryCachePriorityChange(group.id, newPriority)
                    }
                  />
                );
              })}
        </Table.Body>
      </StreamGroupTable>
      {withPagination && (
        <Pagination {...getPaginationProps(pageLinks)} onCursor={handleCursorChange} />
      )}
    </Fragment>
  );
}
