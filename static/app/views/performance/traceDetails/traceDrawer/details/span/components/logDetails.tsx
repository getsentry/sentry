import {Stack} from '@sentry/scraps/layout';

import {FoldSection} from 'sentry/components/foldSection/foldSection';
import {SectionKey} from 'sentry/components/foldSection/sectionKey';
import {t} from 'sentry/locale';
import {LogsAnalyticsPageSource} from 'sentry/utils/analytics/logsAnalyticsEvent';
import {useLogsPageDataQueryResult} from 'sentry/views/explore/contexts/logs/logsPageData';
import {LogsInfiniteTable} from 'sentry/views/explore/logs/tables/logsInfiniteTable';

export function LogDetails() {
  const logsQueryResult = useLogsPageDataQueryResult();

  if (!logsQueryResult?.data?.length) {
    return null;
  }
  return (
    <FoldSection
      sectionKey={SectionKey.LOGS}
      title={t('Logs')}
      disableCollapsePersistence
    >
      <Stack maxHeight="30rem">
        <LogsInfiniteTable
          embedded
          analyticsPageSource={LogsAnalyticsPageSource.TRACE_DETAILS}
        />
      </Stack>
    </FoldSection>
  );
}
