import styled from '@emotion/styled';
import {useQuery} from '@tanstack/react-query';

import {Table, type TableColumnConfig} from '@sentry/scraps/table';
import {LinkTabs} from '@sentry/scraps/tabs';

import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t} from 'sentry/locale';
import type {InternetProtocol} from 'sentry/types/user';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {isDemoModeActive} from 'sentry/utils/demoMode';
import {useLocation} from 'sentry/utils/useLocation';
import {SettingsPageHeader} from 'sentry/views/settings/components/settingsPageHeader';

import {SessionRow} from './sessionRow';

type IpListType = InternetProtocol[] | null;

const COLUMNS: TableColumnConfig[] = [
  {key: 'session', width: 'minmax(150px, 1fr)'},
  {key: 'firstSeen', width: 160},
  {key: 'lastSeen', width: 160},
];

export default function SessionHistory() {
  const location = useLocation();
  const {
    data: ipList = [],
    isLoading,
    isError,
    refetch,
  } = useQuery({
    ...apiOptions.as<IpListType>()('/users/$userId/ips/', {
      path: {userId: 'me'},
      staleTime: 0,
    }),
    enabled: !isDemoModeActive(),
  });

  const maybeTab = location.pathname.split('/').at(-2);
  const activeTab =
    maybeTab === 'settings'
      ? 'settings'
      : maybeTab === 'session-history'
        ? 'sessionHistory'
        : 'settings';

  const routePrefix = '/settings/account/security/';
  return (
    <SentryDocumentTitle title={t('Session History')}>
      <SettingsPageHeader title={t('Security')} />
      <TabsContainer>
        <LinkTabs aria-label={t('Account security')} value={activeTab}>
          {({TabList}) => (
            <TabList>
              <TabList.Item key="settings" to={routePrefix}>
                {t('Settings')}
              </TabList.Item>
              <TabList.Item key="sessionHistory" to={`${routePrefix}session-history/`}>
                {t('Session History')}
              </TabList.Item>
            </TabList>
          )}
        </LinkTabs>
      </TabsContainer>

      <Table
        aria-label={t('Session History')}
        columns={COLUMNS}
        flexibleLastColumn={false}
        scrollable
        header={
          <Table.HeaderRow>
            <Table.HeaderCell>{t('Sessions')}</Table.HeaderCell>
            <Table.HeaderCell>{t('First Seen')}</Table.HeaderCell>
            <Table.HeaderCell>{t('Last Seen')}</Table.HeaderCell>
          </Table.HeaderRow>
        }
      >
        {isError ? (
          <Table.Error onRetry={refetch} />
        ) : isLoading ? (
          <Table.Loading />
        ) : ipList?.length ? (
          ipList.map(({id, ...ipObj}) => <SessionRow key={id} {...ipObj} />)
        ) : (
          <Table.Empty>{t('No sessions found')}</Table.Empty>
        )}
      </Table>
    </SentryDocumentTitle>
  );
}

const TabsContainer = styled('div')`
  margin-bottom: ${p => p.theme.space.xl};
`;
