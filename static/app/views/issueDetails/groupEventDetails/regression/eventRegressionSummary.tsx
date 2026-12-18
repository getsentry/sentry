import {useMemo} from 'react';

import {KeyValueTableCard} from 'sentry/components/tables/keyValueTable';
import {t} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import type {Group} from 'sentry/types/group';
import {defined} from 'sentry/utils/defined';
import {getRegressionKeyValueListData} from 'sentry/utils/profiling/regression';
import {SectionKey} from 'sentry/views/issueDetails/context';
import {FoldSection} from 'sentry/views/issueDetails/foldSection';

interface EventRegressionSummaryProps {
  event: Event;
  group: Group;
}

export function EventRegressionSummary({event, group}: EventRegressionSummaryProps) {
  const data = useMemo(
    () => getRegressionKeyValueListData(group.issueType, event),
    [event, group.issueType]
  );

  if (!defined(data)) {
    return null;
  }

  return (
    <FoldSection
      sectionKey={SectionKey.REGRESSION_SUMMARY}
      title={t('Regression Summary')}
    >
      <KeyValueTableCard contentItems={data.map(item => ({item}))} variant="label" />
    </FoldSection>
  );
}
