import {IconClose} from '@sentry/icons/close';
import {IconLightning} from '@sentry/icons/lightning';

import {Button} from '@sentry/scraps/button';
import {Table} from '@sentry/scraps/table';

import {t, tct} from 'sentry/locale';
import type {Member, Organization} from 'sentry/types/organization';
import {isMemberDisabledFromLimit} from 'sentry/utils/isMemberDisabledFromLimit';

import {UpsellProvider} from 'getsentry/components/upsellProvider';
import {useBillingConfig} from 'getsentry/hooks/useBillingConfig';
import {useSubscription} from 'getsentry/hooks/useSubscription';
import {displayPlanName, getBestPlanForUnlimitedMembers} from 'getsentry/utils/billing';

type Props = {members: Member[]; organization: Organization};

export function MemberListHeader({members, organization}: Props) {
  const subscription = useSubscription({organization});
  const hasDisabledMembers = members.some(isMemberDisabledFromLimit);
  const {data: billingConfig} = useBillingConfig({organization});

  if (!subscription || !hasDisabledMembers || !billingConfig) {
    return null;
  }

  // the best plan is the first one that has unlimited members
  const bestPlan = getBestPlanForUnlimitedMembers(billingConfig, subscription);
  if (!bestPlan) {
    return null;
  }

  return (
    <Table.Row>
      <Table.RowCell column="1 / -1" gap="md" wrap="wrap">
        <IconClose variant="danger" />
        {tct('Multiple members requires [planName] Plan or above', {
          planName: displayPlanName(bestPlan),
        })}
        <UpsellProvider source="member-settings-table-header">
          {({canTrial, onClick}) => (
            <Button
              variant="secondary"
              size="xs"
              onClick={onClick}
              icon={<IconLightning />}
              data-test-id="member-settings-table-header-upsell-button"
            >
              {canTrial ? t('Start Trial') : t('Upgrade')}
            </Button>
          )}
        </UpsellProvider>
      </Table.RowCell>
    </Table.Row>
  );
}
