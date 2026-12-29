import {Fragment} from 'react';
import styled from '@emotion/styled';
import {useQuery} from '@tanstack/react-query';
import {useQueryState} from 'nuqs';
import {PlatformIcon} from 'platformicons';

import {DateTime} from '@sentry/scraps/dateTime';
import {Flex} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Pagination} from '@sentry/scraps/pagination';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';

import {Placeholder} from 'sentry/components/placeholder';
import {t} from 'sentry/locale';
import {selectJsonWithHeaders} from 'sentry/utils/api/apiOptions';
import {getPaginationProps, useGetPaginationCaption} from 'sentry/utils/pagination';
import {useOrganization} from 'sentry/utils/useOrganization';
import {automationFireHistoryApiOptions} from 'sentry/views/automations/hooks';
import {makeMonitorDetailsPathname} from 'sentry/views/detectors/pathnames';

const HISTORY_COLUMNS: TableColumnConfig[] = [
  {key: 'lastTriggered', width: '2fr'},
  {key: 'monitor', width: '2.5fr'},
  {key: 'issue', width: '3.5fr'},
  {key: 'alerts', width: '1fr'},
];

const DEFAULT_HISTORY_PER_PAGE = 10;

type Props = {automationId: string; query?: Record<string, any>};

function Skeletons() {
  return (
    <Fragment>
      {Array.from({length: DEFAULT_HISTORY_PER_PAGE}).map((_, index) => (
        <Table.Row key={index}>
          <Table.RowCell>
            <Placeholder height="20px" />
          </Table.RowCell>
          <Table.RowCell>
            <Placeholder height="20px" />
          </Table.RowCell>
          <Table.RowCell>
            <Placeholder height="20px" />
          </Table.RowCell>
          <Table.RowCell>
            <Placeholder height="20px" />
          </Table.RowCell>
        </Table.Row>
      ))}
    </Fragment>
  );
}

export function AutomationHistoryList({automationId, query}: Props) {
  const limit = DEFAULT_HISTORY_PER_PAGE;
  const org = useOrganization();
  const getPaginationCaption = useGetPaginationCaption();
  const [cursor, setCursor] = useQueryState('cursor', {history: 'push'});

  const {data, isLoading, isError} = useQuery({
    ...automationFireHistoryApiOptions({
      organization: org,
      automationId,
      cursor: cursor ?? undefined,
      limit,
      query,
    }),
    select: selectJsonWithHeaders,
  });

  const fireHistory = data?.json ?? [];
  const pageLinks = data?.headers.Link;
  const totalCountInt = data?.headers['X-Hits'] ?? 0;

  const paginationCaption =
    isLoading || !data?.json
      ? undefined
      : getPaginationCaption({
          cursor,
          limit,
          pageLength: data.json.length,
          total: totalCountInt,
        });

  return (
    <Fragment>
      <Table
        columns={HISTORY_COLUMNS}
        header={
          <Table.HeaderRow>
            <Table.HeaderCell>{t('Last Triggered')}</Table.HeaderCell>
            <Table.HeaderCell>{t('Monitor')}</Table.HeaderCell>
            <Table.HeaderCell>{t('Issue')}</Table.HeaderCell>
            <Table.HeaderCell>{t('Alerts')}</Table.HeaderCell>
          </Table.HeaderRow>
        }
      >
        {isLoading && <Skeletons />}
        {isError && <Table.Error />}
        {!isLoading && !isError && fireHistory.length === 0 && (
          <Table.Empty>{t('No history found')}</Table.Empty>
        )}
        {fireHistory.map((row, index) => (
          <Table.Row key={index}>
            <Table.RowCell>
              <DateTime date={row.lastTriggered} showTimezone />
            </Table.RowCell>
            <Table.RowCell>
              {row.detector ? (
                <StyledLink to={makeMonitorDetailsPathname(org.slug, row.detector.id)}>
                  <TruncatedText>{row.detector.name}</TruncatedText>
                </StyledLink>
              ) : (
                '—'
              )}
            </Table.RowCell>
            <Table.RowCell>
              <StyledLink
                to={{
                  pathname: `/organizations/${org.slug}/issues/${row.group.id}/`,
                  query: {project: row.group.project.id},
                }}
              >
                <Flex gap="xs" align="center">
                  <PlatformIcon
                    platform={row.group.project.platform ?? 'default'}
                    size={16}
                    alt=""
                  />
                  <TruncatedText>
                    {row.group.title ? row.group.title : `#${row.group.id}`}
                  </TruncatedText>
                </Flex>
              </StyledLink>
            </Table.RowCell>
            <Table.RowCell>{row.count}</Table.RowCell>
          </Table.Row>
        ))}
      </Table>
      <StyledPagination
        onCursor={newCursor => {
          setCursor(newCursor ?? null);
        }}
        {...getPaginationProps(pageLinks)}
        caption={paginationCaption}
      />
    </Fragment>
  );
}

const StyledLink = styled(Link)`
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  min-width: 0;
`;

const TruncatedText = styled('span')`
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
`;

const StyledPagination = styled(Pagination)`
  margin: 0;
`;
