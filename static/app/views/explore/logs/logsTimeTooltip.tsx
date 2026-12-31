import React, {Fragment} from 'react';
import {Link} from 'react-router';
import styled from '@emotion/styled';

import {useTimezone, DateTime} from '@sentry/scraps/dateTime';
import {DescriptionList} from '@sentry/scraps/descriptionList';
import {Tooltip} from '@sentry/scraps/tooltip';

import {AutoSelectText} from 'sentry/components/autoSelectText';
import {Duration} from 'sentry/components/duration/duration';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {useOrganization} from 'sentry/utils/useOrganization';

import {OurLogKnownFieldKey} from './types';

type Props = {
  attributes: Record<string, string | number | boolean>;
  children: React.ReactNode;
  timestamp: string | number;
  isTraceItemDetailsPending?: boolean;
  relativeTimeToReplay?: number;
  shouldRender?: boolean;
};

export function TimestampTooltipBody({
  timestamp,
  attributes,
  isTraceItemDetailsPending,
  relativeTime,
  onPointerUp,
}: {
  attributes: Record<string, string | number | boolean>;
  timestamp: string | number;
  isTraceItemDetailsPending?: boolean;
  onPointerUp?: React.PointerEventHandler<HTMLElement>;
  relativeTime?: number;
}) {
  const currentTimezone = useTimezone();
  const organization = useOrganization();
  const preciseTimestamp = attributes[OurLogKnownFieldKey.TIMESTAMP_PRECISE];
  const preciseTimestampMs = preciseTimestamp
    ? Number(preciseTimestamp) / 1_000_000
    : null;
  const timestampToUse = preciseTimestampMs ? new Date(preciseTimestampMs) : timestamp;

  const observedTimeNanos =
    attributes[OurLogKnownFieldKey.OBSERVED_TIMESTAMP_PRECISE] ??
    attributes[OurLogKnownFieldKey.OBSERVED_TIMESTAMP_NANOS];
  const observedTime = observedTimeNanos
    ? new Date(Math.floor(Number(observedTimeNanos) / 1_000_000))
    : null;

  const isUTCLocalTimezone = currentTimezone === 'UTC';

  return (
    <Tooltip.Grid>
      <DescriptionList terms="strong" onPointerUp={onPointerUp}>
        <DescriptionList.Term>{t('Occurred')}</DescriptionList.Term>
        <DescriptionList.Details>
          <TimestampValues>
            <AutoSelectText>
              <DateTime date={timestampToUse} precision="millisecond" showTimezone />
            </AutoSelectText>
            {!isUTCLocalTimezone && (
              <AutoSelectText>
                <DateTime
                  date={timestampToUse}
                  precision="millisecond"
                  showTimezone
                  timezone="UTC"
                />
              </AutoSelectText>
            )}
            <TimestampLabel>
              ({preciseTimestampMs ? String(preciseTimestampMs) : String(timestamp)})
            </TimestampLabel>
          </TimestampValues>
        </DescriptionList.Details>
        {relativeTime && (
          <Fragment>
            <DescriptionList.Term>{t('Relative to Replay Start')}</DescriptionList.Term>
            <DescriptionList.Details>
              <TimestampValues>
                <Duration duration={[Math.abs(relativeTime), 'ms']} precision="ms" />
              </TimestampValues>
            </DescriptionList.Details>
          </Fragment>
        )}
        {isUTCLocalTimezone && (
          <Fragment>
            <DescriptionList.Term />
            <TimestampLabelLinkContainer>
              <TimestampLabelLink
                target="_blank"
                to="/settings/account/details/#timezone"
                onClick={() =>
                  trackAnalytics('logs.timestamp_tooltip.add_timezone_clicked', {
                    organization,
                  })
                }
              >
                <br />
                {t('Add your local timezone')}
              </TimestampLabelLink>
            </TimestampLabelLinkContainer>
          </Fragment>
        )}

        {(observedTime || isTraceItemDetailsPending) && (
          <Fragment>
            <HorizontalRule />
            <DescriptionList.Term>{t('Received')}</DescriptionList.Term>
            <DescriptionList.Details>
              {observedTime ? (
                <TimestampValues>
                  <AutoSelectText>
                    <DateTime date={observedTime} precision="second" showTimezone />
                  </AutoSelectText>
                </TimestampValues>
              ) : (
                <LoadingIndicator size={16} style={{margin: 0}} />
              )}
            </DescriptionList.Details>
          </Fragment>
        )}
      </DescriptionList>
    </Tooltip.Grid>
  );
}

export function LogsTimestampTooltip({
  timestamp,
  attributes,
  children,
  isTraceItemDetailsPending,
  shouldRender = true,
  relativeTimeToReplay: relativeTime,
}: Props) {
  if (!shouldRender) {
    return <Fragment>{children}</Fragment>;
  }

  const handleTooltipPointerUp = (e: React.PointerEvent) => {
    e.stopPropagation();
  };

  return (
    <Tooltip
      aria-label={t('Log timestamp')}
      title={
        <TimestampTooltipBody
          timestamp={timestamp}
          attributes={attributes}
          isTraceItemDetailsPending={isTraceItemDetailsPending}
          relativeTime={relativeTime}
          onPointerUp={handleTooltipPointerUp}
        />
      }
      maxWidth={400}
    >
      {children}
    </Tooltip>
  );
}

const TimestampValues = styled('div')`
  display: flex;
  flex-direction: column;
  gap: ${p => p.theme.space['2xs']};
  font-family: ${p => p.theme.font.family.mono};
`;

const HorizontalRule = styled('hr')`
  grid-column: 1 / -1;
  margin: ${p => p.theme.space.xs} 0;
  border: none;
  border-top: 1px solid ${p => p.theme.tokens.border.primary};
`;

const TimestampLabelLink = styled(Link)`
  line-height: 0.8;
`;

const TimestampLabel = styled('span')`
  color: ${p => p.theme.colors.gray500};
`;

const TimestampLabelLinkContainer = styled(DescriptionList.Details)`
  line-height: 0.8;
`;
