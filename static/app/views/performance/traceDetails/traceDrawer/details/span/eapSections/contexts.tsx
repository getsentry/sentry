import {ContextCard} from 'sentry/components/events/contexts/contextCard';
import {getOrderedContextItemsFromContexts} from 'sentry/components/events/contexts/contextItems';
import {KeyValueTableCardGrid} from 'sentry/components/tables/keyValueTable/keyValueTableCard';
import {t} from 'sentry/locale';
import type {EventTransaction} from 'sentry/types/event';
import type {Project} from 'sentry/types/project';
import {TraceDrawerComponents} from 'sentry/views/performance/traceDetails/traceDrawer/details/styles';
import {TraceDrawerSection} from 'sentry/views/performance/traceDetails/traceDrawer/details/traceDrawerSection';
import {
  AdditionalData,
  hasAdditionalData,
} from 'sentry/views/performance/traceDetails/traceDrawer/details/transaction/sections/additionalData';

export function Contexts({
  contexts,
  extra,
  project,
}: {
  contexts: EventTransaction['contexts'] | undefined;
  extra: EventTransaction['context'] | undefined;
  project: Project | undefined;
}) {
  const extraContexts = getOrderedContextItemsFromContexts({contexts});
  const eventHasExtraContexts = extraContexts.length > 0;
  const eventHasAdditionalData = hasAdditionalData(extra);

  if (!eventHasExtraContexts && !eventHasAdditionalData) {
    return null;
  }

  const extraContextCards = extraContexts.map(({alias, type, value}) => (
    <ContextCard key={alias} type={type} alias={alias} value={value} project={project} />
  ));

  return (
    <TraceDrawerSection
      sectionKey="contexts"
      title={
        <TraceDrawerComponents.SectionTitleWithQuestionTooltip
          title={t('Contexts')}
          tooltipText={t(
            "This data is not indexed and can't be queried in the Trace Explorer. For querying, attach these as attributes to your spans."
          )}
        />
      }
    >
      {eventHasAdditionalData ? <AdditionalData extra={extra} /> : null}
      {eventHasExtraContexts ? (
        <KeyValueTableCardGrid>{extraContextCards}</KeyValueTableCardGrid>
      ) : null}
    </TraceDrawerSection>
  );
}
