import {Container} from '@sentry/scraps/layout';

import {
  SpanProfileDetails,
  type SpanProfileDetailsProps,
} from 'sentry/components/events/interfaces/spans/spanProfileDetails';
import {t} from 'sentry/locale';
import {TraceDrawerSection} from 'sentry/views/performance/traceDetails/traceDrawer/details/traceDrawerSection';

export function ProfileDetails(props: SpanProfileDetailsProps) {
  return (
    <TraceDrawerSection sectionKey="span_profile_details" title={t('Profile')}>
      <Container paddingTop="xs">
        <SpanProfileDetails {...props} />
      </Container>
    </TraceDrawerSection>
  );
}
