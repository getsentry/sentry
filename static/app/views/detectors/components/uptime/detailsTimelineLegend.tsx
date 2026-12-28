import {InfoTip} from '@sentry/scraps/info';
import {Flex, Grid} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';

import {t, tct} from 'sentry/locale';
import {statusToText} from 'sentry/views/insights/uptime/timelineConfig';

import {CheckIndicator} from './checkIndicator';
import {CheckStatus} from './types';

export function DetailsTimelineLegend({showMissedLegend}: {showMissedLegend: boolean}) {
  return (
    <Grid as="ul" columns="max-content 1fr" gap="md" padding="0" marginBottom="0">
      <Grid as="li" align="center" column="1 / -1" columns="subgrid">
        <CheckIndicator status={CheckStatus.SUCCESS} />
        <Flex align="center" gap="md">
          {statusToText[CheckStatus.SUCCESS]}
          <InfoTip
            size="sm"
            aria-label={t('Uptime')}
            title={tct(
              'A check status is considered uptime when it meets the uptime check criteria. [link:Learn more].',
              {
                link: (
                  <ExternalLink href="https://docs.sentry.io/product/alerts/uptime-monitoring/#uptime-check-criteria" />
                ),
              }
            )}
          />
        </Flex>
      </Grid>
      <Grid as="li" align="center" column="1 / -1" columns="subgrid">
        <CheckIndicator status={CheckStatus.FAILURE} />
        <Flex align="center" gap="md">
          {statusToText[CheckStatus.FAILURE]}
          <InfoTip
            size="sm"
            aria-label={t('Failed check')}
            title={tct(
              'A check status is considered as a failure when a check fails but hasn’t recorded three consecutive failures needed for Downtime. [link:Learn more].',
              {
                link: (
                  <ExternalLink href="https://docs.sentry.io/product/alerts/uptime-monitoring/#uptime-check-failures" />
                ),
              }
            )}
          />
        </Flex>
      </Grid>
      <Grid as="li" align="center" column="1 / -1" columns="subgrid">
        <CheckIndicator status={CheckStatus.FAILURE_INCIDENT} />
        <Flex align="center" gap="md">
          {statusToText[CheckStatus.FAILURE_INCIDENT]}
          <InfoTip
            size="sm"
            aria-label={t('Downtime')}
            title={tct(
              'A check status is considered downtime when it fails 3 consecutive times, meeting the Downtime threshold. [link:Learn more].',
              {
                link: (
                  <ExternalLink href="https://docs.sentry.io/product/alerts/uptime-monitoring/#uptime-check-failures" />
                ),
              }
            )}
          />
        </Flex>
      </Grid>
      {showMissedLegend && (
        <Grid as="li" align="center" column="1 / -1" columns="subgrid">
          <CheckIndicator status={CheckStatus.MISSED_WINDOW} />
          <Flex align="center" gap="md">
            {statusToText[CheckStatus.MISSED_WINDOW]}
            <InfoTip
              size="sm"
              aria-label={t('Unknown check status')}
              title={tct(
                'A check status is unknown when Sentry is unable to execute an uptime check at the scheduled time. [link:Learn more].',
                {
                  link: (
                    <ExternalLink href="https://docs.sentry.io/product/alerts/uptime-monitoring/#uptime-check-failures" />
                  ),
                }
              )}
            />
          </Flex>
        </Grid>
      )}
    </Grid>
  );
}
