import {Tag} from '@sentry/scraps/badge';

import {analyzeFrameForRootCause} from 'sentry/components/events/interfaces/analyzeFrames';
import {isAndroidAnrMechanism} from 'sentry/components/events/interfaces/utils';
import {SectionKey} from 'sentry/components/foldSection/sectionKey';
import {
  useStackTraceContext,
  useStackTraceFrameContext,
} from 'sentry/components/stackTrace/stackTraceContext';
import {t} from 'sentry/locale';

export function AnrFrameAction() {
  const {thread, lockAddress} = useStackTraceContext();
  const {event, frame} = useStackTraceFrameContext();
  const mechanism = event.tags?.find(tag => tag.key === 'mechanism')?.value;
  if (!isAndroidAnrMechanism(mechanism)) {
    return null;
  }
  if (!analyzeFrameForRootCause(frame, thread, lockAddress)) {
    return null;
  }
  return (
    <Tag
      variant="warning"
      onClick={clickEvent => {
        clickEvent.stopPropagation();
        document
          .getElementById(SectionKey.SUSPECT_ROOT_CAUSE)
          ?.scrollIntoView({block: 'start', behavior: 'smooth'});
      }}
    >
      {t('Suspect Frame')}
    </Tag>
  );
}
