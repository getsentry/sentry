import moment from 'moment-timezone';

import {Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t, tct} from 'sentry/locale';

import type {Subscription} from 'getsentry/types';
import {formatCurrency} from 'getsentry/utils/formatCurrency';

/**
 * Lists the account credits that will be gone by the time the next billing
 * period starts. Renders nothing when there are none.
 */
export function ExpiringAccountCredits({subscription}: {subscription: Subscription}) {
  // onDemandPeriodEnd is the last day of the current period.
  const nextPeriodStart = moment
    .utc(subscription.onDemandPeriodEnd)
    .add(1, 'day')
    .format('YYYY-MM-DD');
  const expiringCredits = (subscription.accountCredits ?? []).filter(
    ({expiresAt}) => expiresAt !== null && expiresAt <= nextPeriodStart
  );

  if (expiringCredits.length === 0) {
    return null;
  }

  return (
    <Stack as="ul" gap="xs" margin="0" padding="0" aria-label={t('Expiring credits')}>
      {expiringCredits.map(({amountCents, expiresAt}) => (
        <Flex as="li" key={expiresAt}>
          <Text size="sm" variant="warning">
            {tct('[amount] expires [date]', {
              amount: formatCurrency(amountCents),
              date: moment.utc(expiresAt).format('MMM D, YYYY'),
            })}
          </Text>
        </Flex>
      ))}
    </Stack>
  );
}
