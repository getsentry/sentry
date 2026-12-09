import {Tag} from '@sentry/scraps/badge';

import {analyzeFrameForRootCause} from 'sentry/components/events/interfaces/analyzeFrames';
import {
  ANR_ROOT_CAUSE_ANCHOR_ID,
  isAndroidAnrMechanism,
} from 'sentry/components/events/interfaces/utils';
import {
  useStackTraceContext,
  useStackTraceFrameContext,
} from 'sentry/components/stackTrace/stackTraceContext';
import {t} from 'sentry/locale';
import {SectionKey} from 'sentry/views/issueDetails/context';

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
        (
          document.getElementById(SectionKey.SUSPECT_ROOT_CAUSE) ??
          document.getElementById(ANR_ROOT_CAUSE_ANCHOR_ID)
        )?.scrollIntoView({block: 'start', behavior: 'smooth'});
      }}
    >
      {t('Suspect Frame')}
    </Tag>
  );
}
