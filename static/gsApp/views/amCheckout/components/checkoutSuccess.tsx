import type React from 'react';
import styled from '@emotion/styled';
// eslint-disable-next-line no-restricted-imports
import color from 'color';
import moment from 'moment-timezone';
import {motion} from 'motion/react';

import Barcode from 'sentry-images/checkout/barcode.png';
import SentryLogo from 'sentry-images/checkout/sentry-receipt-logo.png';

import {LinkButton, type ButtonProps} from '@sentry/scraps/button';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import {FeedbackButton} from 'sentry/components/feedbackButton/feedbackButton';
import {t, tct} from 'sentry/locale';
import {defined} from 'sentry/utils/defined';
import {useOrganization} from 'sentry/utils/useOrganization';

import {GIGABYTE} from 'getsentry/constants';
import type {
  Charge,
  Invoice,
  InvoiceItem,
  Plan,
  PreviewData,
  PreviewInvoiceItem,
} from 'getsentry/types';
import {
  displayBudgetName,
  displayPrice,
  formatOnDemandDescription,
  formatReservedWithUnits,
  getCreditApplied,
  getCredits,
  getFees,
  getOnDemandItems,
  getPlanIcon,
} from 'getsentry/utils/billing';
import {
  getPlanCategoryName,
  getSingularCategoryName,
  isByteCategory,
} from 'getsentry/utils/dataCategory';
import {
  editPlanButtonAnalytics,
  giveFeedbackButtonAnalytics,
  viewSubscriptionButtonAnalytics,
} from 'getsentry/views/amCheckout/checkoutSuccessAnalytics';
import * as utils from 'getsentry/views/amCheckout/utils';

// The receipt images' sizes, so the receipt keeps its height while they load.
const RECEIPT_LOGO_SIZE = {width: 124, height: 27};
const RECEIPT_BARCODE_SIZE = {width: 280, height: 31};

export interface CheckoutSuccessProps {
  nextQueryParams: string[];
  basePlan?: Plan;
  invoice?: Invoice;
  previewData?: PreviewData;
}

interface ChangesProps {
  creditApplied: number;
  credits: Array<InvoiceItem | PreviewInvoiceItem>;
  fees: Array<InvoiceItem | PreviewInvoiceItem>;
  reservedVolume: Array<InvoiceItem | PreviewInvoiceItem>;
  total: number;
  plan?: Plan;
  planItem?: InvoiceItem | PreviewInvoiceItem;
}

interface ScheduledChangesProps extends ChangesProps {
  effectiveDate: string;
}

interface ReceiptProps extends ChangesProps {
  charges: Charge[];
  dateCreated: string;
  onDemandItems: Array<InvoiceItem | PreviewInvoiceItem>;
  planItem: InvoiceItem;
}

function ScheduledChangeItem({
  firstItem,
  textItems,
  isSubItem,
}: {
  textItems: Array<React.ReactNode | null>;
  firstItem?: React.ReactNode;
  isSubItem?: boolean;
}) {
  return (
    <StyledGrid
      columns="repeat(2, 1fr)"
      align="center"
      paddingLeft={isSubItem ? 'xl' : '0'}
    >
      {firstItem && firstItem}
      {textItems.map((item, index) =>
        item === null ? (
          <div key={index} />
        ) : (
          <Text as="div" key={index}>
            {item}
          </Text>
        )
      )}
    </StyledGrid>
  );
}

function ScheduledChanges({
  plan,
  creditApplied,
  credits,
  fees,
  planItem,
  reservedVolume,
  effectiveDate,
  total,
}: ScheduledChangesProps) {
  const shortInterval = plan ? utils.getShortInterval(plan.billingInterval) : undefined;
  return (
    <Stack
      gap="xl"
      padding="xl 0"
      width="100%"
      maxWidth={{zero: '100%', md: '445px'}}
      borderColor="primary"
      radius="md"
    >
      <Container padding="0 xl">
        <Heading size="lg" as="h2">
          {tct('From [effectiveDate]', {effectiveDate})}
        </Heading>
      </Container>
      {(planItem || reservedVolume.length > 0) && (
        <Stack gap="xs" padding="0 xl">
          {planItem && (
            <ScheduledChangeItem
              firstItem={
                <Flex align="center" gap="sm">
                  {plan && getPlanIcon(plan)}
                  <Text as="span" bold>
                    {tct('[planName] Plan', {
                      planName: plan?.name ?? planItem.description,
                    })}
                  </Text>
                </Flex>
              }
              textItems={[
                `${displayPrice({cents: planItem.amount})}${shortInterval && `/${shortInterval}`}`,
              ]}
            />
          )}
          {reservedVolume.map(item => {
            const category = utils.invoiceItemTypeToDataCategory(item.type);
            if (!defined(category)) {
              return null;
            }
            const quantity = item.data?.quantity ?? 0;
            const reserved = isByteCategory(category) ? quantity / GIGABYTE : quantity;
            if (reserved <= 0) {
              return null;
            }
            const formattedReserved = formatReservedWithUnits(reserved, category, {
              isAbbreviated: true,
              useUnitScaling: true,
            });
            const formattedCategory =
              reserved === 1
                ? getSingularCategoryName({plan, category, capitalize: false})
                : getPlanCategoryName({plan, category, capitalize: false});
            return (
              <ScheduledChangeItem
                isSubItem
                key={item.type}
                textItems={[
                  `${formattedReserved} ${formattedCategory}`,
                  item.amount > 0
                    ? `${displayPrice({cents: item.amount})} ${shortInterval && `/${shortInterval}`}`
                    : null,
                ]}
              />
            );
          })}
        </Stack>
      )}
      {fees.map(item => {
        const adjustedAmount =
          item.type === 'balance_change' ? item.amount * -1 : item.amount;
        return (
          <Container padding="0 xl" key={item.type}>
            <ScheduledChangeItem
              textItems={[item.description, displayPrice({cents: adjustedAmount})]}
            />
          </Container>
        );
      })}
      {creditApplied > 0 && (
        <Container padding="0 xl">
          <ScheduledChangeItem
            textItems={[t('Credit applied'), displayPrice({cents: creditApplied})]}
          />
        </Container>
      )}
      {credits.map(item => {
        const adjustedAmount =
          item.type === 'balance_change' ? item.amount * -1 : item.amount;
        return (
          <Container padding="0 xl" key={item.type}>
            <ScheduledChangeItem
              textItems={[item.description, displayPrice({cents: adjustedAmount})]}
            />
          </Container>
        );
      })}
      <Container borderTopColor="primary" />
      <Flex align="center" justify="between" padding="0 xl">
        <Text as="span" bold>
          {t('Total')}
        </Text>
        <div>
          <Text as="span" size="2xl" bold>
            {displayPrice({cents: total})}
          </Text>
          <Text as="span" size="lg">
            {' USD'}
          </Text>
        </div>
      </Flex>
    </Stack>
  );
}

function ReceiptItem({
  rowItems,
  isSubItem,
}: {
  rowItems: Array<React.ReactNode | null>;
  isSubItem?: boolean;
}) {
  return (
    <StyledGrid
      columns={isSubItem ? '1fr 2fr 1fr' : '2fr 1fr'}
      align="start"
      paddingLeft={isSubItem ? 'xl' : '0'}
    >
      {rowItems.map((item, index) =>
        item === null ? (
          <div key={index} /> // empty grid cell
        ) : (
          <Text as="div" monospace key={index}>
            {item}
          </Text>
        )
      )}
    </StyledGrid>
  );
}

function ReceiptSection({children}: {children: React.ReactNode}) {
  return (
    <DashedContainer width="100%" paddingBottom="xl">
      {children}
    </DashedContainer>
  );
}

function Receipt({
  charges,
  creditApplied,
  credits,
  fees,
  onDemandItems,
  reservedVolume,
  total,
  plan,
  planItem,
  dateCreated,
}: ReceiptProps) {
  const renewalDate = moment(planItem?.periodEnd).add(1, 'day').format('MMM DD YYYY');
  const successfulCharge = charges.find(charge => charge.isPaid);

  return (
    <div data-test-id="receipt">
      <ReceiptSlot />
      <ReceiptPaperContainer>
        <ReceiptPaperShadow />
        <motion.div
          animate={{y: [-600, -575, -400, -380, -360, -340, -7]}}
          transition={{
            duration: 6,
            type: 'tween',
            times: [0.1, 0.2, 0.3, 0.34, 0.36, 0.37, 1],
          }}
        >
          <ReceiptPaper background="primary" borderColor="primary">
            <Stack gap="xl" padding="xl" align="center">
              <img src={SentryLogo} alt={t('Sentry logo')} {...RECEIPT_LOGO_SIZE} />
              <Grid columns="1fr 2fr 1fr" align="center" gap="sm">
                <DateSeparator />
                <Text as="span" size="sm" variant="muted" monospace>
                  {moment(dateCreated).format('MMM D YYYY hh:mm')}
                </Text>
                <DateSeparator />
              </Grid>
              {planItem && (
                <ReceiptSection>
                  <ReceiptItem
                    rowItems={[
                      tct('[planName] Plan', {
                        planName: planItem.description.replace('Subscription to ', ''),
                      }),
                      displayPrice({cents: planItem.amount}),
                    ]}
                  />
                  {reservedVolume.map(item => {
                    const category = utils.invoiceItemTypeToDataCategory(item.type);
                    if (!defined(category)) {
                      return null;
                    }
                    const quantity = item.data?.quantity ?? 0;
                    const reserved = isByteCategory(category)
                      ? quantity / GIGABYTE
                      : quantity;
                    if (reserved <= 0) {
                      return null;
                    }
                    const formattedReserved = formatReservedWithUnits(
                      reserved,
                      category,
                      {isAbbreviated: true, useUnitScaling: true}
                    );
                    const formattedCategory =
                      reserved === 1
                        ? getSingularCategoryName({plan, category})
                        : getPlanCategoryName({plan, category});
                    return (
                      <ReceiptItem
                        key={item.type}
                        isSubItem
                        rowItems={[
                          formattedReserved,
                          formattedCategory,
                          item.amount > 0 ? displayPrice({cents: item.amount}) : null,
                        ]}
                      />
                    );
                  })}
                </ReceiptSection>
              )}
              {onDemandItems.length > 0 && (
                <ReceiptSection>
                  <ReceiptItem
                    rowItems={[
                      tct('[budgetTerm] usage', {
                        budgetTerm: displayBudgetName(plan, {title: true}),
                      }),
                      null,
                    ]}
                  />
                  {onDemandItems.map(item => {
                    const cleanDescription = formatOnDemandDescription(
                      item.description,
                      plan
                    );

                    return (
                      <ReceiptItem
                        key={item.type}
                        isSubItem={false}
                        rowItems={[cleanDescription, displayPrice({cents: item.amount})]}
                      />
                    );
                  })}
                </ReceiptSection>
              )}
              {(creditApplied > 0 || credits.length + fees.length > 0) && (
                <ReceiptSection>
                  {fees.map(item => {
                    return (
                      <ReceiptItem
                        key={item.type}
                        rowItems={[item.description, displayPrice({cents: item.amount})]}
                      />
                    );
                  })}
                  {creditApplied > 0 && (
                    <ReceiptItem
                      rowItems={[
                        t('Credit applied'),
                        displayPrice({cents: creditApplied}),
                      ]}
                    />
                  )}
                  {credits.map(item => {
                    return (
                      <ReceiptItem
                        key={item.type}
                        rowItems={[item.description, displayPrice({cents: item.amount})]}
                      />
                    );
                  })}
                </ReceiptSection>
              )}
              <ReceiptSection>
                <ReceiptItem rowItems={[t('Total'), displayPrice({cents: total})]} />
              </ReceiptSection>
              {(successfulCharge || renewalDate) && (
                <ReceiptSection>
                  {successfulCharge && (
                    <ReceiptItem
                      rowItems={[t('Payment'), `**** ${successfulCharge.cardLast4}`]}
                    />
                  )}
                  {renewalDate && (
                    <ReceiptItem rowItems={[t('Plan Renews'), renewalDate]} />
                  )}
                </ReceiptSection>
              )}
              <img src={Barcode} alt={t('Barcode')} {...RECEIPT_BARCODE_SIZE} />
            </Stack>
            <ZigZagEdge />
          </ReceiptPaper>
        </motion.div>
      </ReceiptPaperContainer>
    </div>
  );
}

const checkoutSuccessFeedbackOptions = {
  formTitle: t('Give feedback'),
  messagePlaceholder: t('How can we make the checkout experience better for you?'),
  tags: {'feedback.source': 'checkout_success', 'feedback.owner': 'billing'},
};

export function CheckoutSuccessFeedbackButton({variant}: Pick<ButtonProps, 'variant'>) {
  return (
    <FeedbackButton
      variant={variant}
      feedbackOptions={checkoutSuccessFeedbackOptions}
      size="md"
      {...giveFeedbackButtonAnalytics}
    />
  );
}

export function EditPlanButton() {
  const organization = useOrganization();

  return (
    <LinkButton
      aria-label={t('Edit plan')}
      href={`/checkout/${organization.slug}/?referrer=checkout_success`}
      {...editPlanButtonAnalytics}
    >
      {t('Edit plan')}
    </LinkButton>
  );
}

type CheckoutResult = Pick<CheckoutSuccessProps, 'invoice' | 'previewData'>;

function getCheckoutTiming({invoice, previewData}: CheckoutResult) {
  const isImmediateCharge = !!invoice; // if they paid for something now, the changes are effective immediately
  const invoiceItems: Array<InvoiceItem | PreviewInvoiceItem> = isImmediateCharge
    ? invoice.items
    : (previewData?.invoiceItems ?? []);
  const planItem = invoiceItems.find(item => item.type === 'subscription');

  // when invoice is provided, we have a renewal date
  const renewalDate =
    planItem && 'periodEnd' in planItem
      ? moment(planItem.periodEnd).add(1, 'day').format('MMMM D, YYYY')
      : undefined;
  const effectiveDate = previewData
    ? moment(previewData.effectiveAt).add(1, 'day').format('MMMM D, YYYY')
    : undefined;

  // if the customer completed checkout without any scheduled changes or a new invoice, the changes
  // are effective immediately but without an immediate charge
  const effectiveToday =
    isImmediateCharge ||
    (effectiveDate && moment(effectiveDate) <= moment().add(1, 'day'));

  return {
    effectiveDate,
    effectiveToday,
    invoiceItems,
    isImmediateCharge,
    planItem,
    renewalDate,
  };
}

/**
 * The heading and sentence that confirm the checkout.
 */
export function getCheckoutSuccessCopy(result: CheckoutResult) {
  const {isImmediateCharge, effectiveToday, renewalDate, effectiveDate} =
    getCheckoutTiming(result);

  const title = isImmediateCharge
    ? t('Pleasure doing business with you')
    : effectiveToday
      ? t('Consider it done')
      : t('Consider it done (soon)');
  const description = isImmediateCharge
    ? tct(
        "We've processed your payment and updated your subscription. Your plan will renew on [date].",
        {date: renewalDate}
      )
    : effectiveToday
      ? t("We've updated your subscription.")
      : tct('No charges today. Your subscription will update on [date].', {
          date: effectiveDate,
        });

  return {title, description};
}

/**
 * The printed receipt for a charge now, or the changes still to come.
 */
export function CheckoutSuccessChanges({
  basePlan,
  invoice,
  previewData,
}: Pick<CheckoutSuccessProps, 'basePlan' | 'invoice' | 'previewData'>) {
  const {effectiveDate, effectiveToday, invoiceItems, planItem} = getCheckoutTiming({
    invoice,
    previewData,
  });
  const data = invoice ?? previewData;
  const reservedVolume = invoiceItems.filter(
    item => item.type.startsWith('reserved_') && !item.type.endsWith('_budget')
  );
  const onDemandItems = getOnDemandItems({invoiceItems});
  const fees = getFees({invoiceItems});
  const credits = getCredits({invoiceItems});
  // XXX: PreviewData never has the 'balance_change' type
  // and instead populates creditApplied with the value of the 'credit_applied' type
  // this is a workaround to ensure we only display CreditApplied if it's not already in the credits array
  const creditApplied = getCreditApplied({
    creditApplied: data?.creditApplied ?? 0,
    invoiceItems,
  });

  const total = invoice
    ? (invoice.amountBilled ?? invoice.amount)
    : (previewData?.billedAmount ?? 0);

  const commonChangesProps = {
    plan: basePlan,
    planItem,
    reservedVolume,
    fees,
    creditApplied,
    total,
    credits,
  };

  if (invoice) {
    return (
      <Receipt
        {...commonChangesProps}
        charges={invoice.charges}
        planItem={planItem as InvoiceItem}
        onDemandItems={onDemandItems}
        dateCreated={invoice.dateCreated}
      />
    );
  }
  if (effectiveToday || !previewData || !effectiveDate) {
    return null;
  }
  return <ScheduledChanges {...commonChangesProps} effectiveDate={effectiveDate} />;
}

export function CheckoutSuccess({
  invoice,
  basePlan,
  nextQueryParams,
  previewData,
}: CheckoutSuccessProps) {
  const organization = useOrganization();
  const {title, description} = getCheckoutSuccessCopy({invoice, previewData});

  return (
    <Flex
      padding="2xl"
      maxWidth="1440px"
      align="center"
      justify="between"
      gap="3xl"
      direction={{zero: 'column', '3xl': 'row'}}
    >
      <Stack align={{zero: 'center', '3xl': 'start'}} maxWidth="500px">
        <Heading size="2xl" as="h1" align={{zero: 'center', '3xl': 'left'}}>
          {title}
        </Heading>
        <Stack gap="2xl" align={{zero: 'center', '3xl': 'start'}}>
          <Text variant="muted" size="lg" align={{zero: 'center', '3xl': 'left'}}>
            {description}
          </Text>
          <Flex
            gap="sm"
            width={{zero: '100%', md: 'auto'}}
            direction={{zero: 'column', md: 'row'}}
          >
            <LinkButton
              variant="primary"
              aria-label={t('View your subscription')}
              to={utils.getSubscriptionOverviewUrl(organization, nextQueryParams)}
              {...viewSubscriptionButtonAnalytics}
            >
              {t('View your subscription')}
            </LinkButton>
            <EditPlanButton />
            <CheckoutSuccessFeedbackButton variant="secondary" />
          </Flex>
        </Stack>
      </Stack>
      <CheckoutSuccessChanges
        basePlan={basePlan}
        invoice={invoice}
        previewData={previewData}
      />
    </Flex>
  );
}

const StyledGrid = styled(Grid)`
  & > :last-child {
    justify-self: end;
  }
`;

const ReceiptSlot = styled('div')`
  width: 445px;
  height: 7px;
  border-radius: ${p => p.theme.radius.md};
  background: ${p => p.theme.colors.gray200};
  box-shadow: 0px 2px 4px 0px
    ${p => color(p.theme.colors.black).lighten(0.08).alpha(0.15).toString()} inset;
`;

const ReceiptPaperContainer = styled('div')`
  position: relative;
  left: 62px;
  top: -7px;
  width: 320px;
  overflow: hidden;
`;

const ReceiptPaperShadow = styled('div')`
  position: relative;
  z-index: 1000;
  top: 0;
  width: 320px;
  height: 7px;
  box-shadow: inset 0 10px 6px -6px
    ${p => color(p.theme.colors.black).lighten(0.05).alpha(0.15).toString()};
`;

const ReceiptPaper = styled(Container)`
  border-top: none;
  border-bottom: none;
`;

const DateSeparator = styled('div')`
  border-top: 1px dashed ${p => p.theme.colors.gray800};
  width: 100%;
`;

const DashedContainer = styled(Container)`
  border-bottom: 1px dashed ${p => p.theme.tokens.border.primary};
`;

const ZigZagEdge = styled('div')`
  --a: 90deg; /* control the angle */
  --s: 10px; /* size of the zig-zag */
  --b: 2px; /* control the thickness */

  /* oxlint-disable-next-line @sentry/scraps/use-semantic-token -- The masked background draws the zigzag border. */
  background: ${p => p.theme.tokens.border.primary};
  height: calc(var(--b) + var(--s) / (2 * tan(var(--a) / 2)));
  --_g: var(--s) repeat-x
    conic-gradient(
      from calc(var(--a) / -2) at bottom,
      #0000,
      #000 1deg calc(var(--a) - 1deg),
      #0000 var(--a)
    );
  mask:
    50% calc(-1 * var(--b)) / var(--_g) exclude,
    50% / var(--_g);
`;
