import {useState} from 'react';
import styled from '@emotion/styled';
import {useQuery} from '@tanstack/react-query';

import {Tag} from '@sentry/scraps/badge';
import {EmptyState} from '@sentry/scraps/emptyState';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Table} from '@sentry/scraps/table';
import {Tabs} from '@sentry/scraps/tabs';
import {Text} from '@sentry/scraps/text';

import {AnalyticsArea} from 'sentry/components/analyticsArea';
import {ErrorBoundary} from 'sentry/components/errorBoundary';
import * as Layout from 'sentry/components/layouts/thirds';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {TimeSince} from 'sentry/components/timeSince';
import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';
import {Bars} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/bars';
import {TopBar} from 'sentry/views/navigation/topBar';
import {RouteError} from 'sentry/views/routeError';

import {AnomalyChart} from './anomalyChart';
import {ANOMALY_REFETCH_INTERVAL_MS, currentAnomaliesQueryOptions} from './api';
import {bucketByStartHour, getAnomalyPath} from './utils';

type TabKey = 'ongoing' | 'resolved' | 'ruled-out';

const COLUMNS = [
  {key: 'title', width: 'minmax(240px, 1fr)'},
  {key: 'project', width: '160px'},
  {key: 'metric', width: '200px'},
  {key: 'urgency', width: '110px'},
  {key: 'started', width: '140px'},
];

const RowLink = styled(Link)`
  ${Table.rowLinkStyle}
`;

function urgencyVariant(urgency: string) {
  switch (urgency) {
    case 'high':
    case 'critical':
      return 'danger' as const;
    case 'medium':
      return 'warning' as const;
    default:
      return 'muted' as const;
  }
}

function AnomaliesPage() {
  const organization = useOrganization();
  const {projects} = useProjects();
  const [tab, setTab] = useState<TabKey>('ongoing');

  const {data, isPending, isError, error} = useQuery({
    ...currentAnomaliesQueryOptions(organization.slug),
    refetchInterval: ANOMALY_REFETCH_INTERVAL_MS,
  });

  const anomalies = data?.anomalies ?? [];
  const projectName = (id: string) =>
    projects.find(project => project.id === id)?.slug ?? id;

  return (
    <SentryDocumentTitle title={t('Anomalies')} orgSlug={organization.slug}>
      <ErrorBoundary>
        {isError ? (
          <Stack flex={1} padding="2xl 3xl">
            <RouteError error={error} />
          </Stack>
        ) : (
          <Stack flex={1}>
            <TopBar.Slot
              name="breadcrumbs"
              title={{type: 'page-title', label: t('Anomalies')}}
            />
            <Layout.Body>
              <Layout.Main width="full">
                <Stack gap="xl">
                  <AnomalyChart
                    title={t('Anomalies detected over time')}
                    description={t(
                      'Currently open anomalies, grouped by the hour their change started. Closed anomalies are not available from the API.'
                    )}
                    isLoading={isPending}
                    plottables={
                      anomalies.length
                        ? [
                            new Bars(bucketByStartHour(anomalies), {
                              alias: t('Anomalies'),
                            }),
                          ]
                        : []
                    }
                  />

                  <Tabs aria-label={t('Anomaly status')} value={tab} onChange={setTab}>
                    {({TabList, TabPanels}) => (
                      <Stack gap="md">
                        <TabList>
                          <TabList.Item key="ongoing">
                            {t('Ongoing')}
                            {data ? ` (${anomalies.length})` : ''}
                          </TabList.Item>
                          <TabList.Item key="resolved">{t('Resolved')}</TabList.Item>
                          <TabList.Item key="ruled-out">{t('Ruled out')}</TabList.Item>
                        </TabList>
                        <TabPanels>
                          <TabPanels.Item key="ongoing">
                            {isPending ? (
                              <LoadingIndicator />
                            ) : (
                              <Table
                                columns={COLUMNS}
                                header={
                                  <Table.HeaderRow>
                                    <Table.HeaderCell>{t('Anomaly')}</Table.HeaderCell>
                                    <Table.HeaderCell>{t('Project')}</Table.HeaderCell>
                                    <Table.HeaderCell>{t('Metric')}</Table.HeaderCell>
                                    <Table.HeaderCell>{t('Urgency')}</Table.HeaderCell>
                                    <Table.HeaderCell>{t('Started')}</Table.HeaderCell>
                                  </Table.HeaderRow>
                                }
                              >
                                {anomalies.length ? (
                                  anomalies.map(anomaly => (
                                    <Table.Row key={anomaly.groupKey}>
                                      <Table.RowCell>
                                        <RowLink
                                          to={getAnomalyPath(
                                            organization.slug,
                                            anomaly.groupKey
                                          )}
                                        >
                                          {anomaly.title}
                                        </RowLink>
                                      </Table.RowCell>
                                      <Table.RowCell>
                                        <Text ellipsis>
                                          {projectName(anomaly.projectId)}
                                        </Text>
                                      </Table.RowCell>
                                      <Table.RowCell>
                                        <Text ellipsis>
                                          {anomaly.evidence.signal} ·{' '}
                                          {anomaly.evidence.metric}
                                        </Text>
                                      </Table.RowCell>
                                      <Table.RowCell>
                                        <Tag variant={urgencyVariant(anomaly.urgency)}>
                                          {anomaly.urgency}
                                        </Tag>
                                      </Table.RowCell>
                                      <Table.RowCell>
                                        <TimeSince date={anomaly.evidence.startedAt} />
                                      </Table.RowCell>
                                    </Table.Row>
                                  ))
                                ) : (
                                  <Table.Empty>{t('No ongoing anomalies')}</Table.Empty>
                                )}
                              </Table>
                            )}
                          </TabPanels.Item>
                          <TabPanels.Item key="resolved">
                            <Container padding="2xl">
                              <EmptyState
                                title={t('Resolved anomalies are not available yet')}
                                description={t(
                                  'The anomaly detection API only returns anomalies that are still open.'
                                )}
                              />
                            </Container>
                          </TabPanels.Item>
                          <TabPanels.Item key="ruled-out">
                            <Container padding="2xl">
                              <EmptyState
                                title={t('Ruled out anomalies are not available yet')}
                                description={t(
                                  'Nothing in the anomaly detection API records that an anomaly was ruled out.'
                                )}
                              />
                            </Container>
                          </TabPanels.Item>
                        </TabPanels>
                      </Stack>
                    )}
                  </Tabs>
                  <Flex>
                    <Text size="sm" variant="muted">
                      {data?.evaluatedTo
                        ? t('Detector evaluated through %s', data.evaluatedTo)
                        : t('Detector has not evaluated this organization yet')}
                    </Text>
                  </Flex>
                </Stack>
              </Layout.Main>
            </Layout.Body>
          </Stack>
        )}
      </ErrorBoundary>
    </SentryDocumentTitle>
  );
}

export default function AnomaliesView() {
  return (
    <AnalyticsArea name="anomalies.list" overrideParent>
      <AnomaliesPage />
    </AnalyticsArea>
  );
}
