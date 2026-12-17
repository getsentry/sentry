import {Fragment} from 'react';
import {useTheme} from '@emotion/react';
import styled from '@emotion/styled';
import {IconStar} from '@sentry/icons/star';
import type {Location} from 'history';

import {LinkButton} from '@sentry/scraps/button';
import {EmptyState} from '@sentry/scraps/emptyState';
import {Flex} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Table} from '@sentry/scraps/table';

import type {DateTimeObject} from 'sentry/components/charts/utils';
import {COLLAPSE_COUNT, CollapsePanel} from 'sentry/components/collapsePanel';
import {LoadingError} from 'sentry/components/loadingError';
import {t, tct} from 'sentry/locale';
import type {Organization, SavedQueryVersions} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import type {TableData, TableDataRow} from 'sentry/utils/discover/discoverQuery';
import {DiscoverQuery} from 'sentry/utils/discover/discoverQuery';
import {EventView} from 'sentry/utils/discover/eventView';
import {getFieldRenderer} from 'sentry/utils/discover/fieldRenderers';
import type {QueryError} from 'sentry/utils/discover/genericDiscoverQuery';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {useNavigate} from 'sentry/utils/useNavigate';
import {transactionSummaryRouteWithQuery} from 'sentry/views/performance/transactionSummary/utils';

import {ProjectBadge, ProjectBadgeContainer, TeamInsightsTable} from './styles';
import {groupByTrend} from './utils';

const USER_MISERY_FIELD = 'user_misery(span.duration,300)';

type TeamMiseryProps = {
  isLoading: boolean;
  location: Location;
  organization: Organization;
  periodTableData: TableData | null;
  projects: Project[];
  weekTableData: TableData | null;
  error?: QueryError | null;
  period?: string | null;
};

function TeamMisery({
  organization,
  location,
  projects,
  periodTableData,
  weekTableData,
  isLoading,
  period,
  error,
}: TeamMiseryProps) {
  const navigate = useNavigate();
  const theme = useTheme();
  const miseryRenderer =
    periodTableData?.meta &&
    getFieldRenderer(USER_MISERY_FIELD, periodTableData.meta, false);

  // Calculate trend, so we can sort based on it
  const sortedTableData = (periodTableData?.data ?? [])
    .map(dataRow => {
      const weekRow = weekTableData?.data.find(
        row => row.project === dataRow.project && row.transaction === dataRow.transaction
      );

      const trend = weekRow
        ? ((dataRow[USER_MISERY_FIELD] as number) -
            (weekRow[USER_MISERY_FIELD] as number)) *
          100
        : null;

      return {...dataRow, trend} as TableDataRow & {trend: number};
    })
    .filter(x => x.trend !== null)
    .sort((a, b) => Math.abs(b.trend) - Math.abs(a.trend));

  const groupedData = groupByTrend(sortedTableData);

  if (error) {
    return <LoadingError />;
  }

  return (
    <CollapsePanel items={groupedData.length}>
      {({isExpanded, showMoreButton}) => (
        <Fragment>
          <StyledSimpleTable
            header={
              <Table.HeaderRow>
                <Table.HeaderCell>
                  <Flex align="center">
                    <StyledIconStar isSolid variant="warning" /> {t('Key transaction')}
                  </Flex>
                </Table.HeaderCell>
                <Table.HeaderCell>{t('Project')}</Table.HeaderCell>
                <Table.HeaderCell>{tct('Last [period]', {period})}</Table.HeaderCell>
                <Table.HeaderCell>{t('Last 7 Days')}</Table.HeaderCell>
                <Table.HeaderCell>
                  <RightAligned>{t('Change')}</RightAligned>
                </Table.HeaderCell>
              </Table.HeaderRow>
            }
          >
            {isLoading && <Table.Loading />}
            {!isLoading &&
              (projects.length === 0 || periodTableData?.data?.length === 0) && (
                <Table.Empty>
                  <EmptyState
                    title={t('No key transactions starred by this team')}
                    action={
                      <LinkButton
                        size="sm"
                        external
                        href="https://docs.sentry.io/product/performance/transaction-summary/#starring-key-transactions"
                      >
                        {t('Learn More')}
                      </LinkButton>
                    }
                  />
                </Table.Empty>
              )}
            {!isLoading &&
              groupedData.map((dataRow, idx) => {
                const project = projects.find(({slug}) => dataRow.project === slug);
                const {trend, project: projectId, transaction} = dataRow;

                const weekRow = weekTableData?.data.find(
                  row => row.project === projectId && row.transaction === transaction
                );
                if (!weekRow || trend === null) {
                  return null;
                }

                const periodMisery = miseryRenderer?.(dataRow, {
                  organization,
                  location,
                  navigate,
                  theme,
                });
                const weekMisery =
                  weekRow &&
                  miseryRenderer?.(weekRow, {organization, location, navigate, theme});
                const trendValue = Math.round(Math.abs(trend));

                if (idx >= COLLAPSE_COUNT && !isExpanded) {
                  return null;
                }

                return (
                  <Table.Row key={idx}>
                    <Table.RowCell>
                      <KeyTransactionTitleWrapper>
                        <div>
                          <StyledIconStar isSolid variant="warning" />
                        </div>
                        <TransactionWrapper>
                          <Link
                            to={transactionSummaryRouteWithQuery({
                              organization,
                              transaction: dataRow.transaction as string,
                              projectID: project?.id,
                              query: {query: 'transaction.duration:<15m'},
                            })}
                          >
                            {dataRow.transaction}
                          </Link>
                        </TransactionWrapper>
                      </KeyTransactionTitleWrapper>
                    </Table.RowCell>
                    <Table.RowCell>
                      <ProjectBadgeContainer>
                        {project && <ProjectBadge avatarSize={18} project={project} />}
                      </ProjectBadgeContainer>
                    </Table.RowCell>
                    <Table.RowCell>{periodMisery}</Table.RowCell>
                    <Table.RowCell>{weekMisery ?? '\u2014'}</Table.RowCell>
                    <Table.RowCell justify="end">
                      {trendValue === 0 ? (
                        <SubText>
                          {'0\u0025 '}
                          {t('change')}
                        </SubText>
                      ) : (
                        <TrendText
                          color={
                            trend >= 0
                              ? theme.tokens.content.success
                              : theme.tokens.content.danger
                          }
                        >
                          {`${trendValue}\u0025 `}
                          {trend >= 0 ? t('better') : t('worse')}
                        </TrendText>
                      )}
                    </Table.RowCell>
                  </Table.Row>
                );
              })}
          </StyledSimpleTable>
          {!isLoading && showMoreButton}
        </Fragment>
      )}
    </CollapsePanel>
  );
}

type Props = {
  location: Location;
  organization: Organization;
  projects: Project[];
  teamId: string;
  end?: string;
  period?: string | null;
  start?: string;
} & DateTimeObject;

export function TeamMiseryWrapper({
  organization,
  teamId,
  projects,
  location,
  period,
  start,
  end,
}: Props) {
  if (projects.length === 0) {
    return (
      <TeamMisery
        isLoading={false}
        organization={organization}
        location={location}
        projects={[]}
        period={period}
        periodTableData={{data: []}}
        weekTableData={{data: []}}
      />
    );
  }

  const commonEventView = {
    id: undefined,
    query: 'span.duration:<15m is_starred_transaction:true is_transaction:true',
    dataset: DiscoverDatasets.SPANS,
    projects: [],
    version: 2 as SavedQueryVersions,
    orderby: '-epm',
    teams: [Number(teamId)],
    fields: ['transaction', 'project', 'epm()', 'count_unique(user)', USER_MISERY_FIELD],
  };
  const periodEventView = EventView.fromSavedQuery({
    ...commonEventView,
    name: 'periodMisery',
    range: period ?? undefined,
    start,
    end,
  });

  const weekEventView = EventView.fromSavedQuery({
    ...commonEventView,
    name: 'weekMisery',
    range: '7d',
  });

  return (
    <DiscoverQuery
      eventView={periodEventView}
      orgSlug={organization.slug}
      location={location}
    >
      {({isLoading, tableData: periodTableData, error}) => (
        <DiscoverQuery
          eventView={weekEventView}
          orgSlug={organization.slug}
          location={location}
        >
          {({isLoading: isWeekLoading, tableData: weekTableData, error: weekError}) => (
            <TeamMisery
              isLoading={isLoading || isWeekLoading}
              organization={organization}
              location={location}
              projects={projects}
              period={period}
              periodTableData={periodTableData}
              weekTableData={weekTableData}
              error={error ?? weekError}
            />
          )}
        </DiscoverQuery>
      )}
    </DiscoverQuery>
  );
}

const StyledSimpleTable = styled(TeamInsightsTable)`
  grid-template-columns: 1.25fr 0.5fr 112px 112px 0.25fr;
`;

const KeyTransactionTitleWrapper = styled('div')`
  width: 100%;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  display: flex;
  align-items: center;
`;

const StyledIconStar = styled(IconStar)`
  display: block;
  margin-right: ${p => p.theme.space.md};
  margin-bottom: ${p => p.theme.space.xs};
`;

const TransactionWrapper = styled('div')`
  display: block;
  width: 100%;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
`;

const RightAligned = styled('span')`
  text-align: right;
`;

const SubText = styled('div')`
  color: ${p => p.theme.tokens.content.secondary};
`;

const TrendText = styled('div')<{color: string}>`
  color: ${p => p.color};
`;
