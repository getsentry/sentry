import styled from '@emotion/styled';

import {
  SpanProfileDetails,
  useSpanProfileDetails,
  type SpanProfileDetailsMetadata,
  type SpanProfileDetailsProps,
} from 'sentry/components/events/interfaces/spans/spanProfileDetails';
import {t} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import {defined} from 'sentry/utils/defined';
import {TraceDrawerSection} from 'sentry/views/performance/traceDetails/traceDrawer/details/traceDrawerSection';

export function ProfileDetails({
  organization,
  metadata,
  span,
}: {
  metadata: SpanProfileDetailsMetadata;
  organization: Organization;
  span: Readonly<SpanProfileDetailsProps['span']>;
}) {
  const {profile, frames} = useSpanProfileDetails(organization, metadata, span);

  if (!defined(profile) || frames.length === 0) {
    return null;
  }

  return (
    <TraceDrawerSection sectionKey="span_profile_details" title={t('Profile')}>
      <EmbededContentWrapper>
        <SpanProfileDetails metadata={metadata} span={span} />
      </EmbededContentWrapper>
    </TraceDrawerSection>
  );
}

const EmbededContentWrapper = styled('div')`
  margin-top: ${p => p.theme.space.xs};
`;
