import {parseAsString, parseAsStringLiteral, useQueryStates} from 'nuqs';

import {Alert} from '@sentry/scraps/alert';
import {CompactSelect} from '@sentry/scraps/compactSelect';
import {Flex, Grid, Stack} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Pagination} from '@sentry/scraps/pagination';

import {t} from 'sentry/locale';
import {getPaginationProps} from 'sentry/utils/pagination';
import {MutableSearch} from 'sentry/utils/tokenizeSearch';
import {FromIssueBanner} from 'sentry/views/explore/sessions/fromIssue';

import {useRouteSessionIds} from './api';
import {UsersPageFilters} from './common';
import {RouteFilter} from './routeFilter';
import {SaveUsersQueryButton} from './saveUsersQueryButton';
import {USER_SORT_LABELS, USER_SORTS, useUsers, useUserStats} from './usersApi';
import {UsersSearchBar} from './usersSearchBar';
import {ReleaseAdoptionTable, UsersOverTimeChart, UsersStatCards} from './usersStats';
import {UsersTable} from './usersTable';

const SORT_OPTIONS = USER_SORTS.map(value => ({value, label: USER_SORT_LABELS[value]}));

/**
 * The query with the users whose sessions visited `route`, by session id.
 */
function withRoute(query: string, sessionIds: string[] | null) {
  if (!sessionIds) {
    return query;
  }
  const search = new MutableSearch(query);
  // Session ids from spans: keep only users with one of those sessions.
  search.addFilterValueList('session.id', sessionIds.length ? sessionIds : ['none']);
  return search.formatString();
}

/**
 * The Users page: who they are, how many and how they fared, then each of them
 * ranked by what went wrong, expandable into their sessions.
 */
export function UsersList() {
  const [{query, sort, route, cursor}, setParams] = useQueryStates({
    query: parseAsString.withDefault(''),
    sort: parseAsStringLiteral(USER_SORTS).withDefault('affected'),
    route: parseAsString,
    cursor: parseAsString,
  });
  const routeSessions = useRouteSessionIds(route);
  const effectiveQuery = withRoute(query, routeSessions.sessionIds);
  const waitingForRoute = !!route && routeSessions.isPending;

  const stats = useUserStats({query: effectiveQuery});
  const users = useUsers({query: effectiveQuery, sort, cursor: cursor ?? undefined});

  const addRelease = (release: string) => {
    const search = new MutableSearch(query);
    search.setFilterValues('release', [release]);
    setParams({query: search.formatString(), cursor: null});
  };

  return (
    <Stack gap="lg">
      <Flex gap="md" wrap="wrap" align="center">
        <UsersPageFilters />
        <Flex flex={1} minWidth="320px">
          <UsersSearchBar
            initialQuery={query}
            onSearch={newQuery => setParams({query: newQuery || null, cursor: null})}
          />
        </Flex>
        <RouteFilter
          route={route}
          onChange={value => setParams({route: value, cursor: null})}
        />
        <SaveUsersQueryButton query={query} sort={sort} />
      </Flex>

      <FromIssueBanner />

      {stats.data?.narrowed && (
        <Alert variant="info">
          {t(
            'More than 1,000,000 users match this search, so the numbers below cover the first 1,000,000 of them. Narrow the search or the date range to count them all.'
          )}
        </Alert>
      )}

      <UsersStatCards stats={stats.data} isPending={waitingForRoute || stats.isPending} />

      <Grid
        columns={{zero: '1fr', lg: 'minmax(0, 2fr) minmax(0, 1fr)'}}
        gap="lg"
        align="stretch"
      >
        <UsersOverTimeChart
          title={t('Unique users')}
          labels={{
            users: t('Users'),
            affected: t('Affected by errors'),
            crashed: t('Crashed'),
          }}
          points={stats.data?.series ?? []}
          interval={stats.data?.interval ?? 3600}
          isPending={waitingForRoute || stats.isPending}
          error={stats.error}
        />
        <ReleaseAdoptionTable
          stats={stats.data}
          isPending={waitingForRoute || stats.isPending}
          onSelectRelease={addRelease}
        />
      </Grid>

      <Flex gap="md" align="center" justify="end">
        <CompactSelect
          menuTitle={t('Sort by')}
          value={sort}
          options={SORT_OPTIONS}
          onChange={option => setParams({sort: option.value, cursor: null})}
          trigger={triggerProps => (
            <OverlayTrigger.Button {...triggerProps} size="sm">
              {t('Sort: %s', USER_SORT_LABELS[sort])}
            </OverlayTrigger.Button>
          )}
        />
      </Flex>
      <UsersTable
        users={users.data?.json ?? []}
        isPending={waitingForRoute || users.isPending}
        error={users.error ?? routeSessions.error}
        isFiltered={!!effectiveQuery}
      />
      <Pagination
        {...getPaginationProps(users.data?.headers.Link)}
        onCursor={newCursor => setParams({cursor: newCursor ?? null})}
      />
    </Stack>
  );
}
