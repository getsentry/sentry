import {useEffect, useRef} from 'react';

import {Input} from '@sentry/scraps/input';
import {Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import type {AdminConfirmRenderProps} from 'admin/components/adminConfirmationModal';

function parseBillingDay(value: string): number | null {
  const day = Number(value);
  return Number.isInteger(day) && day >= 1 && day <= 31 ? day : null;
}

/**
 * Rendered as part of a openAdminConfirmModal call
 */
export function SetContractBillingDayAction({
  onConfirm,
  setConfirmCallback,
  disableConfirmButton,
}: AdminConfirmRenderProps) {
  // Holds the latest value so the confirm callback (registered once on mount)
  // always reads the current input.
  const billingDayRef = useRef<number | null>(null);

  useEffect(() => {
    disableConfirmButton(true);
    setConfirmCallback(params => {
      onConfirm?.({...params, billingDayOfMonth: billingDayRef.current});
    });
    // Only register the callback once on mount. setConfirmCallback is recreated
    // on every parent render and updates parent state, so depending on it would
    // cause an infinite render loop.
    // eslint-disable-next-line react-hooks/exhaustive-deps, react/exhaustive-effect-dependencies
  }, []);

  return (
    <Stack gap="md">
      <Text>
        Bill this customer on a new day of the month. The current on-demand period ends on
        the next billing day, so it can get shorter or longer, and the billing period
        moves to the new day in the month it already ends in. Day 31 falls on the last day
        of shorter months. No invoice or proration is created.
      </Text>
      <Input
        type="number"
        min={1}
        max={31}
        aria-label="Billing day of month"
        placeholder="1-31"
        onChange={e => {
          billingDayRef.current = parseBillingDay(e.target.value);
          disableConfirmButton(billingDayRef.current === null);
        }}
      />
    </Stack>
  );
}
