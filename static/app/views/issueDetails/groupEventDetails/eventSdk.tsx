import {AnnotatedText} from 'sentry/components/events/meta/annotatedText';
import {KeyValueTableCard} from 'sentry/components/tables/keyValueTable/keyValueTableCard';
import {t} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import {isEmptyObject} from 'sentry/utils/object/isEmptyObject';
import {SectionKey} from 'sentry/views/issueDetails/context';
import {FoldSection} from 'sentry/views/issueDetails/foldSection';

type Props = {meta?: Record<any, any>; sdk?: Event['sdk']};

export function EventSdk({sdk, meta}: Props) {
  if (!sdk || isEmptyObject(sdk)) {
    return null;
  }

  return (
    <FoldSection title={t('SDK')} sectionKey={SectionKey.SDK} initialCollapse>
      <KeyValueTableCard
        variant="label"
        contentItems={[
          {
            item: {
              key: 'name',
              subject: t('Name'),
              value: meta?.name?.[''] ? (
                <AnnotatedText value={sdk.name} meta={meta?.name?.['']} />
              ) : (
                sdk.name
              ),
            },
          },
          {
            item: {
              key: 'version',
              subject: t('Version'),
              value: meta?.version?.[''] ? (
                <AnnotatedText value={sdk.version} meta={meta?.version?.['']} />
              ) : (
                sdk.version
              ),
            },
          },
        ]}
      />
    </FoldSection>
  );
}
