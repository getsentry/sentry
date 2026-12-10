import {Fragment} from 'react';
import {useQuery} from '@tanstack/react-query';
import moment from 'moment-timezone';
import {debounce, parseAsString, parseAsStringLiteral, useQueryStates} from 'nuqs';

import {CompactSelect} from '@sentry/scraps/compactSelect';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Pagination} from '@sentry/scraps/pagination';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {SearchBar} from 'sentry/components/searchBar';
import {DEFAULT_DEBOUNCE_DURATION} from 'sentry/constants';
import {t} from 'sentry/locale';
import type {User} from 'sentry/types/user';
import {apiOptions, selectJsonWithHeaders} from 'sentry/utils/api/apiOptions';
import {getPaginationProps} from 'sentry/utils/pagination';
import {BreadcrumbTitle} from 'sentry/views/settings/components/settingsBreadcrumb/breadcrumbTitle';

const USERS_COLUMNS: TableColumnConfig[] = [
  {key: 'user', width: 'minmax(0, 1fr)'},
  {key: 'joined', width: 'max-content'},
  {key: 'lastLogin', width: 'max-content'},
];

type Status = 'active' | 'disabled';

const STATUS_OPTIONS: Array<{label: string; value: Status}> = [
  {value: 'active', label: t('Active')},
  {value: 'disabled', label: t('Disabled')},
];

const STATUS_VALUES = STATUS_OPTIONS.map(option => option.value);

export default function AdminUsers() {
  const [{query, status, cursor}, setSearchParams] = useQueryStates({
    query: parseAsString.withDefault(''),
    status: parseAsStringLiteral(STATUS_VALUES),
    cursor: parseAsString,
  });

  const {data, isPending, isError, refetch} = useQuery({
    ...apiOptions.as<User[]>()('/users/', {
      query: {
        query,
        status: status ?? undefined,
        sortBy: 'date',
        cursor: cursor ?? undefined,
        per_page: 50,
      },
      staleTime: 0,
    }),
    select: selectJsonWithHeaders,
  });

  const users = data?.json;
  const pageLinks = data?.headers.Link;

  const onSearch = (searchQuery: string) =>
    setSearchParams(
      {query: searchQuery, cursor: null},
      {limitUrlUpdates: debounce(DEFAULT_DEBOUNCE_DURATION), history: 'replace'}
    );

  return (
    <Fragment>
      <BreadcrumbTitle title={t('Users')} />
      <Flex align="center" gap="md" paddingBottom="xl">
        <Container flexGrow={1}>
          {containerProps => (
            <SearchBar
              {...containerProps}
              placeholder={t('Search users')}
              onChange={onSearch}
              query={query}
            />
          )}
        </Container>
        <CompactSelect
          clearable
          trigger={triggerProps => (
            <OverlayTrigger.Button {...triggerProps} size="sm" prefix={t('Status')}>
              {STATUS_OPTIONS.find(option => option.value === status)?.label ?? t('Any')}
            </OverlayTrigger.Button>
          )}
          value={status ?? undefined}
          options={STATUS_OPTIONS}
          onChange={option =>
            setSearchParams(
              {status: option?.value ?? null, cursor: null},
              {history: 'push'}
            )
          }
        />
      </Flex>

      {isError ? (
        <LoadingError onRetry={refetch} />
      ) : isPending ? (
        <LoadingIndicator />
      ) : (
        <Table
          columns={USERS_COLUMNS}
          header={
            <Table.HeaderRow>
              <Table.HeaderCell>{t('User')}</Table.HeaderCell>
              <Table.HeaderCell>{t('Joined')}</Table.HeaderCell>
              <Table.HeaderCell>{t('Last Login')}</Table.HeaderCell>
            </Table.HeaderRow>
          }
        >
          {users?.length ? (
            users.map(user => (
              <Table.Row key={user.id}>
                <Table.RowCell>
                  <Stack>
                    <Link to={`/manage/users/${user.id}/`}>
                      <Text bold variant="accent">
                        {user.username}
                      </Text>
                    </Link>
                    {user.email !== user.username && (
                      <Text size="sm" variant="muted">
                        {user.email}
                      </Text>
                    )}
                  </Stack>
                </Table.RowCell>
                <Table.RowCell>{moment(user.dateJoined).format('ll')}</Table.RowCell>
                <Table.RowCell>{moment(user.lastLogin).format('ll')}</Table.RowCell>
              </Table.Row>
            ))
          ) : (
            <Table.Empty>{t('No users found.')}</Table.Empty>
          )}
        </Table>
      )}

      {pageLinks && <Pagination {...getPaginationProps(pageLinks)} />}
    </Fragment>
  );
}
