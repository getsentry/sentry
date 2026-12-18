import {Fragment} from 'react';
import {css, type Theme} from '@emotion/react';

import {Stack} from '@sentry/scraps/layout';
import {openModal, type ModalRenderProps} from '@sentry/scraps/modal';
import {Text} from '@sentry/scraps/text';

import {t, tct} from 'sentry/locale';
import type {DataCategory} from 'sentry/types/dataCategory';
import type {Organization} from 'sentry/types/organization';

import type {Subscription} from 'getsentry/types';
import {displayBudgetName} from 'getsentry/utils/billing';
import {SharedSpendLimitPriceTable} from 'getsentry/views/spendLimits/sharedSpendLimitPriceTable';

function SpendLimitsPricingModal({
  Header,
  Body,
  subscription,
  organization,
}: Pick<ModalRenderProps, 'Header' | 'Body'> & {
  organization: Organization;
  subscription: Subscription;
}) {
  const addOnDataCategories = Object.values(subscription.addOns ?? {}).flatMap(
    addOn => addOn.dataCategories
  );
  const includedAddOns = Object.values(subscription.addOns ?? {})
    .filter(addOn => addOn.enabled)
    .map(addOn => addOn.apiName);
  const currentReserved = Object.fromEntries(
    Object.entries(subscription.categories)
      .filter(([category]) => !addOnDataCategories.includes(category as DataCategory))
      .map(([category, categoryInfo]) => [category, categoryInfo.reserved ?? 0])
  );
  const title = t('%(budgetTerm)s pricing', {
    budgetTerm: displayBudgetName(subscription.planDetails, {title: true}),
  });
  return (
    <Fragment>
      <Header title={title} />
      <Body>
        <Stack gap="xl">
          <Text variant="muted">
            {tct(
              "[budgetTerm] lets you go beyond what's included in your plan. It applies across all products on a first-come, first-served basis, and you're only charged for what you use -- if your monthly usage stays within your plan, you won't pay extra.",
              {budgetTerm: displayBudgetName(subscription.planDetails, {title: true})}
            )}
          </Text>
          <SharedSpendLimitPriceTable
            organization={organization}
            activePlan={subscription.planDetails}
            includedAddOns={includedAddOns}
            currentReserved={currentReserved}
          />
        </Stack>
      </Body>
    </Fragment>
  );
}

export function openSpendLimitsPricingModal({
  subscription,
  organization,
  theme,
}: {
  organization: Organization;
  subscription: Subscription;
  theme: Theme;
}) {
  openModal(
    modalProps => (
      <SpendLimitsPricingModal
        {...modalProps}
        organization={organization}
        subscription={subscription}
      />
    ),
    {modalCss: modalCss(theme)}
  );
}

const modalCss = (theme: Theme) => css`
  @media (min-width: ${theme.breakpoints.md}) {
    width: 850px;
  }
`;
