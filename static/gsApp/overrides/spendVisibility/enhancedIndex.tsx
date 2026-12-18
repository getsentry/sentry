import {useQueryState} from 'nuqs';

import {DataCategory} from 'sentry/types/dataCategory';
import {parseAsScalar} from 'sentry/utils/url/parseAsScalar';
import {OrganizationStatsInner} from 'sentry/views/organizationStats/index';
import type {OrganizationStatsProps} from 'sentry/views/organizationStats/types';

import {useSubscription} from 'getsentry/hooks/useSubscription';

import {EnhancedUsageStatsOrganization} from './enhancedUsageStatsOrganization';

export function EnhancedOrganizationStats(props: OrganizationStatsProps) {
  const {organization} = props;
  const [spikeCursor] = useQueryState('spikeCursor', parseAsScalar);
  const subscription = useSubscription();
  // Show Transactions only to orgs whose plan bills for them, e.g. AM1 and AM2.
  const showTransactions = subscription?.planDetails.categories.includes(
    DataCategory.TRANSACTIONS
  );

  return (
    <OrganizationStatsInner
      {...props}
      showTransactions={showTransactions}
      renderUsageStatsOrg={args => (
        <EnhancedUsageStatsOrganization
          isSingleProject={args.isSingleProject}
          projectIds={args.projectIds}
          organization={organization}
          dataCategory={args.dataCategory}
          dataCategoryName={args.dataCategoryName}
          dataDatetime={args.dataDatetime}
          chartTransform={args.chartTransform}
          handleChangeState={args.handleChangeState}
          spikeCursor={spikeCursor ?? undefined}
          dataCategoryApiName={args.dataCategoryApiName}
          clientDiscard={args.clientDiscard}
        />
      )}
    />
  );
}
