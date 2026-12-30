import moment from 'moment-timezone';

import {Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t, tct} from 'sentry/locale';

import type {Subscription} from 'getsentry/types';
import {formatCurrency} from 'getsentry/utils/formatCurrency';

/**
 * Lists account credits by expiry date when some of them will be gone by the
 * time the next billing period starts. Renders nothing otherwise.
 */
export function AccountCreditBreakdown({subscription}: {subscription: Subscription}) {
  const credits = subscription.accountCredits ?? [];
  // onDemandPeriodEnd is the last day of the current period.
  const nextPeriodStart = moment
    .utc(subscription.onDemandPeriodEnd)
    .add(1, 'day')
    .format('YYYY-MM-DD');
  const expiresThisPeriod = (expiresAt: string | null) =>
    expiresAt !== null && expiresAt <= nextPeriodStart;

  if (!credits.some(credit => expiresThisPeriod(credit.expiresAt))) {
    return null;
  }

  return (
    <Stack as="ul" gap="xs" margin="0" padding="0" aria-label={t('Account credits')}>
      {credits.map(({amountCents, expiresAt}) => (
        <Flex as="li" key={expiresAt ?? 'permanent'}>
          <Text size="sm" variant={expiresThisPeriod(expiresAt) ? 'warning' : 'muted'}>
            {expiresAt
              ? tct('[amount] expires [date]', {
                  amount: formatCurrency(amountCents),
                  date: moment.utc(expiresAt).format('MMM D, YYYY'),
                })
              : tct('[amount] never expires', {amount: formatCurrency(amountCents)})}
          </Text>
        </Flex>
      ))}
    </Stack>
  );
}
