import {Stack} from '@sentry/scraps/layout';

import {t} from 'sentry/locale';
import {LogsAnalyticsPageSource} from 'sentry/utils/analytics/logsAnalyticsEvent';
import {useLogsPageDataQueryResult} from 'sentry/views/explore/contexts/logs/logsPageData';
import {LogsInfiniteTable} from 'sentry/views/explore/logs/tables/logsInfiniteTable';
import {TraceDrawerSection} from 'sentry/views/performance/traceDetails/traceDrawer/details/traceDrawerSection';

export function LogDetails() {
  const logsQueryResult = useLogsPageDataQueryResult();

  if (!logsQueryResult?.data?.length) {
    return null;
  }
  return (
    <TraceDrawerSection sectionKey="logs" title={t('Logs')}>
      <Stack maxHeight="30rem">
        <LogsInfiniteTable
          embedded
          analyticsPageSource={LogsAnalyticsPageSource.TRACE_DETAILS}
        />
      </Stack>
    </TraceDrawerSection>
  );
}
