import {Fragment, useEffect, useState, type ReactNode} from 'react';
import {css} from '@emotion/react';
import styled from '@emotion/styled';
import {useMutation, useQuery, useQueryClient} from '@tanstack/react-query';
import moment from 'moment-timezone';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {DateTime} from '@sentry/scraps/dateTime';
import {InputGroup} from '@sentry/scraps/input';
import {Flex, Grid, Stack} from '@sentry/scraps/layout';
import {openModal, type ModalRenderProps} from '@sentry/scraps/modal';
import {Switch} from '@sentry/scraps/switch';
import {Heading, Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';
import {ToggleCard} from '@sentry/scraps/toggleCard';

import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t, tct} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {
  seerCreditCheckApiOptions,
  seerCreditChecksFilter,
  type SeerCreditDenialReason,
  type SeerCreditOperation,
} from 'sentry/utils/seer/useSeerCreditCheck';

import {
  getDailyLimitResetsAt,
  SeerContactAdminButton,
} from 'getsentry/components/ai/seerOutOfCreditsNotice';
import {useSeerTopUpRequest} from 'getsentry/components/ai/useSeerTopUpRequest';
import {AuthenticatePayment} from 'getsentry/components/authenticatePayment';
import {CreditCardForm} from 'getsentry/components/creditCardEdit/form';
import {StripeWrapper} from 'getsentry/components/stripeWrapper';
import {SubscriptionLoadingFallback} from 'getsentry/components/subscriptionLoadingFallback';
import {usePaymentIntentData} from 'getsentry/hooks/useIntentData';
import {useSubscription} from 'getsentry/hooks/useSubscription';
import {displayPrice, displayPriceWithCents} from 'getsentry/utils/billing';
import {trackGetsentryAnalytics} from 'getsentry/utils/trackGetsentryAnalytics';
import {
  seerWalletAutoTopUpOptions,
  seerWalletBalanceOptions,
  type SeerWalletAutoTopUp,
  type SeerWalletBalance,
} from 'getsentry/views/subscriptionPage/seerWallet/seerWalletOptions';

const DEFAULT_AMOUNT_CENTS = 1500;
const AMOUNT_PRESETS_CENTS = [DEFAULT_AMOUNT_CENTS, 2500, 5000];

interface AutoTopUpModalOptions {
  organization: Organization;
  /**
   * Why Seer stopped, when whoever opened the modal knows, such as a link from
   * Slack. Members are told the credit check's current reason instead when it
   * has one, since the link may be old.
   */
  denialReason?: SeerCreditDenialReason | null;
  /**
   * What opened the modal, for analytics.
   */
  source?: string;
}

type AutoTopUpModalProps = AutoTopUpModalOptions & ModalRenderProps;

type AutoTopUpSettings = Pick<
  SeerWalletAutoTopUp,
  'enabled' | 'thresholdCredits' | 'topUpCredits' | 'dailySpendCapCents'
>;

type AutoTopUpFormProps = AutoTopUpModalProps & {
  autoTopUp: SeerWalletAutoTopUp;
  balanceCredits: number;
  creditPriceCents: number;
  purchased: SeerWalletBalance['purchased'];
};

type PaymentVerification = {
  clientSecret: string;
  paymentIntentId: string;
  required: boolean;
};

type PaymentRequiredResponse = {
  detail?: string;
  invoiceGuid?: string;
  verification?: PaymentVerification;
};

/**
 * Auto-reload stays off until its first refill is paid. Once the customer pays,
 * the settings are sent again to turn it on, and nothing is charged twice
 * because the paid refill lifts the balance above the threshold.
 */
type PendingPayment = {
  invoiceGuid: string;
  settings: AutoTopUpSettings;
  detail?: string;
  verification?: PaymentVerification;
};

function parseWholeNumber(value: string) {
  const digits = value.replace(/\D/g, '');
  return digits ? parseInt(digits, 10) : null;
}

function toWholeDollarCents(cents: number) {
  return Math.floor(cents / 100) * 100;
}

function getInitialAmount(autoTopUp: SeerWalletAutoTopUp, creditPriceCents: number) {
  // Turning off keeps the amount, so this is also what turning back on shows. Until
  // the first save, the API returns the minimum, which is the first preset.
  const savedCents = toWholeDollarCents(autoTopUp.topUpCredits * creditPriceCents);
  return {cents: savedCents, isCustom: !AMOUNT_PRESETS_CENTS.includes(savedCents)};
}

/**
 * Seer auto-reload settings. Only billing members can change them, so everyone
 * else is asked to contact their admins instead.
 */
function AutoTopUpModal(props: AutoTopUpModalProps) {
  if (!props.organization.access.includes('org:billing')) {
    return <AutoTopUpContactAdmin {...props} />;
  }
  return <AutoTopUpSettingsLoader {...props} />;
}

function AutoTopUpHeader({Header}: Pick<ModalRenderProps, 'Header'>) {
  return (
    <Header closeButton>
      <Stack gap="xs">
        <Heading as="h2" size="xl">
          {t('Auto-reload credits')}
        </Heading>
        <Text size="lg" variant="muted">
          {t(
            'Automatically purchase credits when your balance is low, for uninterrupted Seer usage'
          )}
        </Text>
      </Stack>
    </Header>
  );
}

// Members can't read auto-reload, so the message says only what stopped Seer.
const MEMBER_MESSAGE: Record<SeerCreditDenialReason | 'unknown', string> = {
  not_enough_credits: t(
    'Your organization does not have enough Seer credits. Only owners and billing members can manage auto-reload, so ask your admin to check it.'
  ),
  daily_cap_exceeded: t(
    'Your organization hit its daily Seer usage limit. Only owners and billing members can change the limit, so ask your admin to raise it.'
  ),
  unknown: t(
    'Only owners and billing members can manage auto-reload. Ask your admin to turn it on or raise the daily usage limit.'
  ),
};

/**
 * A link can come from any operation that Seer stopped, so the modal checks the
 * one with the largest estimate in `SEER_OPERATION_ESTIMATES`
 * (src/sentry/seer/credits.py). A cheaper one, such as a chat message, can pass
 * on a balance that still blocks Autofix and tell members Seer is available.
 */
const SEER_MODAL_CREDIT_CHECK_OPERATION: SeerCreditOperation = 'autofix_pr_iteration';

type SeerStatus = {
  denialReason: SeerCreditDenialReason | null;
  /**
   * The credit check says Seer can run, so there's nothing to ask admins for.
   */
  isAvailable: boolean;
};

function toSeerStatus(
  check:
    | {denialReason: SeerCreditDenialReason | null; hasEnoughCredits: boolean}
    | undefined,
  linkDenialReason: SeerCreditDenialReason | null | undefined
): SeerStatus {
  if (!check) {
    return {denialReason: linkDenialReason ?? null, isAvailable: false};
  }
  return {
    denialReason: check.hasEnoughCredits ? null : check.denialReason,
    isAvailable: check.hasEnoughCredits,
  };
}

/**
 * Why Seer is stopped now. A link's reason can be a day old, and the daily
 * usage limit resets at midnight UTC, so the credit check's answer wins. The
 * link's reason only counts when the check doesn't run or fails.
 */
function useSeerStatus(
  organization: Organization,
  linkDenialReason: SeerCreditDenialReason | null | undefined
) {
  // Same gate as useSeerCreditCheck. Members can call the check.
  const isChecking = organization.features.includes('token-billed-seer-enabled');
  const {data, isFetchedAfterMount, refetch} = useQuery({
    ...seerCreditCheckApiOptions(organization, SEER_MODAL_CREDIT_CHECK_OPERATION),
    enabled: isChecking,
    retry: false,
  });

  return {
    ...toSeerStatus(isChecking ? data : undefined, linkDenialReason),
    // Credits can change between mounts, so a cached answer, such as the
    // chat's or this modal's last time open, waits for the check to run again.
    isPending: isChecking && !isFetchedAfterMount,
    /**
     * Asks the credit check again. The modal can stay open past a reset, so
     * this runs right before emailing admins.
     */
    recheck: async (): Promise<SeerStatus> => {
      if (!isChecking) {
        return toSeerStatus(undefined, linkDenialReason);
      }
      // A failed recheck keeps the last answer, or the link's reason without one.
      const result = await refetch();
      return toSeerStatus(result.data, linkDenialReason);
    },
  };
}

/**
 * Loads the subscription itself, so the modal doesn't depend on the page having
 * loaded it. Who the member can ask depends on it.
 */
function ContactAdminContent({
  Body,
  Footer,
  closeModal,
  organization,
  denialReason: linkDenialReason,
}: AutoTopUpModalProps) {
  const subscription = useSubscription({organization});
  const {escalation, isLoading, hasRequested, isRequesting, requestCredits} =
    useSeerTopUpRequest(organization);
  const {denialReason, isAvailable, isPending, recheck} = useSeerStatus(
    organization,
    linkDenialReason
  );
  const [isRechecking, setIsRechecking] = useState(false);

  if (!subscription) {
    return <SubscriptionLoadingFallback organization={organization} />;
  }

  async function handleContactAdmin() {
    setIsRechecking(true);
    // The recheck updates the check this renders from, so finding Seer running
    // again also swaps the message.
    const current = await recheck();
    setIsRechecking(false);
    // Don't email admins about credits or a limit that has since reset.
    if (!current.isAvailable) {
      requestCredits(current.denialReason);
    }
  }

  return (
    <Fragment>
      <Body>
        {isPending ? (
          <LoadingIndicator />
        ) : isAvailable ? (
          <Text as="p" size="lg">
            {t('Seer is available, so there is no need to contact your admin.')}
          </Text>
        ) : (
          <Stack gap="md">
            <Text as="p" size="lg">
              {MEMBER_MESSAGE[denialReason ?? 'unknown']}
            </Text>
            {denialReason === 'daily_cap_exceeded' && (
              <Text as="p" size="lg">
                {tct('This will reset at [time].', {
                  time: (
                    <DateTime date={getDailyLimitResetsAt()} mode="time" showTimezone />
                  ),
                })}
              </Text>
            )}
          </Stack>
        )}
      </Body>
      <Footer>
        <Grid flow="column" align="center" gap="md">
          <Button onClick={closeModal}>{t('Close')}</Button>
          {escalation === 'request' && !isLoading && !isPending && !isAvailable && (
            <SeerContactAdminButton
              variant="primary"
              onRequestCredits={handleContactAdmin}
              isRequestingCredits={isRechecking || isRequesting}
              hasRequestedCredits={hasRequested}
            />
          )}
        </Grid>
      </Footer>
    </Fragment>
  );
}

/**
 * Members without billing access can't read or change auto-reload. Members of
 * self-serve orgs can email their admins, about what stopped Seer when the
 * modal knows; members of orgs that buy through an account team only see who to
 * ask.
 */
function AutoTopUpContactAdmin(props: AutoTopUpModalProps) {
  // Outside the subscription loader, so the modal keeps its title and close
  // button while the subscription loads or if it fails to.
  return (
    <Fragment>
      <AutoTopUpHeader Header={props.Header} />
      <ContactAdminContent {...props} />
    </Fragment>
  );
}

/**
 * Loads the wallet itself so the modal can be opened from anywhere; on the
 * billing page the wallet card has already loaded it, so it shows straight from
 * the cache.
 */
function AutoTopUpSettingsLoader(props: AutoTopUpModalProps) {
  const {Header, Body, organization} = props;
  const balanceQuery = useQuery(seerWalletBalanceOptions(organization));
  const autoTopUpQuery = useQuery(seerWalletAutoTopUpOptions(organization));

  // The wallet only includes credit pricing for billing roles, the only ones
  // offered auto-reload.
  const creditPriceCents = balanceQuery.data?.creditPriceCents;

  if (balanceQuery.data && autoTopUpQuery.data && creditPriceCents !== undefined) {
    return (
      <AutoTopUpForm
        {...props}
        autoTopUp={autoTopUpQuery.data}
        balanceCredits={balanceQuery.data.balance}
        creditPriceCents={creditPriceCents}
        purchased={balanceQuery.data.purchased}
      />
    );
  }

  const isError =
    balanceQuery.isError ||
    autoTopUpQuery.isError ||
    (balanceQuery.data && creditPriceCents === undefined);

  return (
    <Fragment>
      <Header closeButton>
        <Heading as="h2" size="xl">
          {t('Auto-reload credits')}
        </Heading>
      </Header>
      <Body>
        {isError ? (
          <LoadingError
            message={t('Unable to load your Seer credits.')}
            onRetry={() => {
              balanceQuery.refetch();
              autoTopUpQuery.refetch();
            }}
          />
        ) : (
          <LoadingIndicator />
        )}
      </Body>
    </Fragment>
  );
}

function getAutoReloadChange(wasEnabled: boolean, enabled: boolean) {
  if (wasEnabled === enabled) {
    return 'updated';
  }
  return enabled ? 'turned_on' : 'turned_off';
}

function AutoTopUpForm({
  Header,
  Body,
  Footer,
  closeModal,
  organization,
  autoTopUp,
  balanceCredits,
  creditPriceCents,
  purchased,
  source,
}: AutoTopUpFormProps) {
  const queryClient = useQueryClient();
  // The daily usage limit applies whether or not auto-reload is on, so the form
  // saves with the switch in either position.
  const [isEnabled, setIsEnabled] = useState(autoTopUp.enabled);
  const isTurningOn = isEnabled && !autoTopUp.enabled;
  const isTurningOff = !isEnabled && autoTopUp.enabled;
  // The backend bills an auto-reload once the balance is at or below the threshold.
  const isChargedNow = isTurningOn && balanceCredits <= autoTopUp.thresholdCredits;
  const [isConfirmingTurnOff, setIsConfirmingTurnOff] = useState(false);
  const [initialAmount] = useState(() => getInitialAmount(autoTopUp, creditPriceCents));
  const [amountCents, setAmountCents] = useState(initialAmount.cents);
  const [isCustomAmount, setIsCustomAmount] = useState(initialAmount.isCustom);
  const [dailyLimitCents, setDailyLimitCents] = useState(
    autoTopUp.dailySpendCapCents === null
      ? null
      : toWholeDollarCents(autoTopUp.dailySpendCapCents)
  );
  const [error, setError] = useState<string | null>(null);
  const [pendingPayment, setPendingPayment] = useState<PendingPayment | null>(null);

  const refreshWallet = () => {
    queryClient.invalidateQueries({
      queryKey: seerWalletAutoTopUpOptions(organization).queryKey,
    });
    // Turning on can bill credits right away, so refresh the balance as well.
    queryClient.invalidateQueries({
      queryKey: seerWalletBalanceOptions(organization).queryKey,
    });
    // Turning on auto-reload can unblock Seer, so let gated buttons recheck.
    queryClient.invalidateQueries(seerCreditChecksFilter(organization));
  };

  // The credit amount is hidden while auto-reload is off, so saving then keeps
  // the saved amount for when it's turned back on.
  const topUpCredits = isEnabled
    ? Math.floor(amountCents / creditPriceCents)
    : autoTopUp.topUpCredits;
  const isAmountTooLow = topUpCredits < autoTopUp.minTopUpCredits;
  const enteredSettings: AutoTopUpSettings = {
    enabled: isEnabled,
    thresholdCredits: autoTopUp.thresholdCredits,
    topUpCredits,
    dailySpendCapCents: dailyLimitCents,
  };

  const {mutate: save, isPending} = useMutation({
    mutationFn: (data: AutoTopUpSettings) =>
      fetchMutation<SeerWalletAutoTopUp>({
        url: getApiUrl('/customers/$organizationIdOrSlug/seer-wallet/auto-top-up/', {
          path: {organizationIdOrSlug: organization.slug},
        }),
        method: 'PUT',
        data,
      }),
    onSuccess: data => {
      trackGetsentryAnalytics('seer_credits.auto_reload_saved', {
        organization,
        change: getAutoReloadChange(autoTopUp.enabled, data.enabled),
        enabled: data.enabled,
        result: 'success',
        source,
      });
      refreshWallet();
      if (data.enabled === autoTopUp.enabled) {
        toast.success(t('Settings saved'));
      } else if (data.enabled) {
        toast.success(t('Auto-reload turned on'));
      } else {
        toast.success(t('Auto-reload turned off'));
      }
      closeModal();
    },
    onError: (err, settings) => {
      const payment = getPendingPayment(err, settings);
      if (payment) {
        setPendingPayment(payment);
        return;
      }
      trackGetsentryAnalytics('seer_credits.auto_reload_saved', {
        organization,
        change: getAutoReloadChange(autoTopUp.enabled, settings.enabled),
        enabled: settings.enabled,
        result: 'error',
        source,
      });
      const fieldErrors = err instanceof RequestError ? err.responseJSON : undefined;
      setIsConfirmingTurnOff(false);
      setError(
        fieldErrors
          ? Object.values(fieldErrors).flat().join(' ')
          : t('Unable to save your auto-reload settings.')
      );
    },
  });

  if (pendingPayment) {
    const returnToSettings = (message?: string) => {
      setPendingPayment(null);
      setError(message ?? null);
    };
    const sendSettingsAgain = () => {
      refreshWallet();
      setPendingPayment(null);
      save(pendingPayment.settings);
    };
    return (
      <Fragment>
        <Header closeButton>
          <Heading as="h2" size="xl">
            {pendingPayment.verification
              ? t('Verify payment')
              : t('Pay for Seer credits')}
          </Heading>
        </Header>
        <Body>
          {pendingPayment.verification ? (
            <StripeWrapper>
              <AuthenticatePayment
                clientSecret={pendingPayment.verification.clientSecret}
                invoiceGuid={pendingPayment.invoiceGuid}
                organization={organization}
                onCancel={() => returnToSettings()}
                onFailure={returnToSettings}
                onSuccess={sendSettingsAgain}
              />
            </StripeWrapper>
          ) : (
            <PayPendingInvoice
              organization={organization}
              invoiceGuid={pendingPayment.invoiceGuid}
              detail={pendingPayment.detail}
              onCancel={() => returnToSettings()}
              onFailure={returnToSettings}
              onSuccess={sendSettingsAgain}
            />
          )}
        </Body>
      </Fragment>
    );
  }

  if (isConfirmingTurnOff) {
    return (
      <Fragment>
        <Header closeButton>
          <Heading as="h2" size="xl">
            {t('Turn off auto-reload?')}
          </Heading>
        </Header>
        <Body>
          <Text as="p" size="lg">
            <TurnOffMessage purchased={purchased} />
          </Text>
        </Body>
        <Footer>
          <Grid flow="column" align="center" gap="md">
            <Button
              onClick={() => {
                setIsEnabled(true);
                setIsConfirmingTurnOff(false);
              }}
            >
              {t('Keep it on')}
            </Button>
            <Button
              variant="danger"
              busy={isPending}
              onClick={() => save(enteredSettings)}
            >
              {t('Turn off')}
            </Button>
          </Grid>
        </Footer>
      </Fragment>
    );
  }

  const amountPrice = displayPriceWithCents({cents: amountCents});

  return (
    <Fragment>
      <AutoTopUpHeader Header={Header} />
      <Body>
        <Stack gap="2xl">
          {error && (
            <Alert variant="danger" showIcon={false}>
              {error}
            </Alert>
          )}
          <Flex justify="between" align="center" gap="md">
            <Text as="label" htmlFor="seer-auto-reload-enabled" bold>
              {t('Auto-reload enabled')}
            </Text>
            <Switch
              id="seer-auto-reload-enabled"
              size="lg"
              checked={isEnabled}
              onChange={e => setIsEnabled(e.target.checked)}
            />
          </Flex>
          {isEnabled && (
            <Stack gap="lg">
              <Stack gap="xs">
                <Text id="seer-auto-load-amount-label" bold>
                  {t('Credit amount')}
                </Text>
                <Text>
                  {tct(
                    'Whenever your credits are at or below [threshold], purchase this amount',
                    {
                      threshold: displayPrice({
                        cents: autoTopUp.thresholdCredits * creditPriceCents,
                      }),
                    }
                  )}
                </Text>
              </Stack>
              <Stack gap="md">
                <Grid
                  role="radiogroup"
                  aria-labelledby="seer-auto-load-amount-label"
                  columns={`repeat(${AMOUNT_PRESETS_CENTS.length + 1}, minmax(0, 1fr))`}
                  gap="sm"
                >
                  {AMOUNT_PRESETS_CENTS.map(cents => {
                    const isSelected = !isCustomAmount && cents === amountCents;
                    return (
                      <AmountCard
                        key={cents}
                        value={String(cents)}
                        checked={isSelected}
                        onChange={() => {
                          setAmountCents(cents);
                          setIsCustomAmount(false);
                        }}
                      >
                        <Text bold variant={isSelected ? 'accent' : 'primary'}>
                          {displayPrice({cents})}
                        </Text>
                        <Text size="sm" variant="muted" align="center">
                          {tct('[credits] credits', {
                            credits: Math.floor(
                              cents / creditPriceCents
                            ).toLocaleString(),
                          })}
                        </Text>
                      </AmountCard>
                    );
                  })}
                  <AmountCard
                    value="custom"
                    checked={isCustomAmount}
                    onChange={() => setIsCustomAmount(true)}
                  >
                    <Text bold variant={isCustomAmount ? 'accent' : 'primary'}>
                      {t('Custom')}
                    </Text>
                  </AmountCard>
                </Grid>
                {isCustomAmount && (
                  <DollarInput
                    aria-label={t('Custom credit amount')}
                    cents={amountCents}
                    creditPriceCents={creditPriceCents}
                    onChange={cents => setAmountCents(cents ?? 0)}
                  />
                )}
                {isAmountTooLow && (
                  <Text size="sm" variant="danger">
                    {tct('The credit amount must be at least [price].', {
                      price: displayPrice({
                        cents: autoTopUp.minTopUpCredits * creditPriceCents,
                      }),
                    })}
                  </Text>
                )}
              </Stack>
            </Stack>
          )}
          <Stack gap="lg">
            <Stack gap="xs">
              <Text as="label" htmlFor="seer-auto-load-daily-limit" bold>
                {t('Daily usage limit')}
              </Text>
              <Text>
                {t('When reached, pause Seer usage for the day. Resets at 00:00 UTC')}
              </Text>
            </Stack>
            <DollarInput
              id="seer-auto-load-daily-limit"
              cents={dailyLimitCents}
              creditPriceCents={creditPriceCents}
              placeholder={t('No limit')}
              onChange={setDailyLimitCents}
            />
            {dailyLimitCents === 0 && (
              <Text size="sm" variant="warning">
                {t('A $0 limit turns off all Seer usage.')}
              </Text>
            )}
          </Stack>
          {isChargedNow && (
            <DueNow justify="between" align="center" gap="md" padding="lg" radius="md">
              <Stack gap="xs">
                <Text size="lg" bold>
                  {t('Due now')}
                </Text>
                <Text size="sm" variant="muted">
                  {t('Purchased credits expire after 12 months')}
                </Text>
              </Stack>
              <Stack gap="xs" align="end">
                <Text size="lg" bold>
                  {amountPrice}
                </Text>
                <Text size="sm" variant="muted">
                  {t('Plus tax')}
                </Text>
              </Stack>
            </DueNow>
          )}
        </Stack>
      </Body>
      <Footer>
        <Grid flow="column" align="center" gap="md">
          <Button onClick={closeModal}>{t('Cancel')}</Button>
          <Button
            variant="primary"
            busy={isPending}
            disabled={isAmountTooLow}
            onClick={() =>
              isTurningOff ? setIsConfirmingTurnOff(true) : save(enteredSettings)
            }
          >
            {isChargedNow
              ? tct('Save and pay [price] + tax', {price: amountPrice})
              : t('Save')}
          </Button>
        </Grid>
      </Footer>
    </Fragment>
  );
}

function getPendingPayment(
  error: unknown,
  settings: AutoTopUpSettings
): PendingPayment | null {
  if (!(error instanceof RequestError) || error.status !== 402) {
    return null;
  }
  const response = error.responseJSON as PaymentRequiredResponse | undefined;
  if (!response?.invoiceGuid) {
    return null;
  }
  const verification = response.verification;
  return {
    invoiceGuid: response.invoiceGuid,
    settings,
    detail: response.detail,
    verification:
      verification?.required && verification.clientSecret ? verification : undefined,
  };
}

/**
 * Pays a refill that is still open from an earlier attempt, or one the card on
 * file declined. Pay Now resumes a 3D Secure challenge that is still waiting,
 * and otherwise lets the customer pay with another card.
 */
function PayPendingInvoice({
  organization,
  invoiceGuid,
  detail,
  onCancel,
  onFailure,
  onSuccess,
}: {
  invoiceGuid: string;
  onCancel: () => void;
  onFailure: (message: string) => void;
  onSuccess: () => void;
  organization: Organization;
  detail?: string;
}) {
  // The payment form needs the amount up front. This shares its query, so the
  // intent is created once.
  const {intentData, isLoading, isError, isFetching, error} = usePaymentIntentData({
    organizationSlug: organization.slug,
    invoiceId: invoiceGuid,
  });
  // A failed refetch keeps the earlier error on the query until the next request
  // settles, so only a finished request counts as a failure.
  const failed = isError && !isFetching;

  useEffect(() => {
    if (failed) {
      onFailure(error ?? t('We could not start the payment. Please try again.'));
    }
  }, [failed, error, onFailure]);

  // The payment form reads the same query. Mounting it on a failed query
  // refetches it, which puts this component back to loading and unmounts the
  // form, so it would request the intent again in a loop.
  if (isLoading || isError) {
    return <LoadingIndicator />;
  }

  return (
    <Stack gap="md">
      {detail && <Text as="p">{detail}</Text>}
      <CreditCardForm
        organization={organization}
        budgetTerm={t('pay-as-you-go')}
        cardMode="payment"
        invoiceGuid={invoiceGuid}
        amount={intentData ? Number(intentData.amount) : undefined}
        buttonText={t('Pay Now')}
        onCancel={onCancel}
        onSuccess={onSuccess}
      />
    </Stack>
  );
}

function TurnOffMessage({purchased}: {purchased: SeerWalletBalance['purchased']}) {
  if (purchased.remaining <= 0) {
    return t('When your included credits run out, Seer pauses until they reset.');
  }

  const credits = purchased.remaining.toLocaleString();
  if (purchased.expiresAt) {
    return tct(
      'Your [credits] purchased credits will remain, and expire on [date]. When they run out, Seer pauses until your included credits reset.',
      {credits, date: moment(purchased.expiresAt).format('MMM D, YYYY')}
    );
  }
  return tct(
    'Your [credits] purchased credits will remain. When they run out, Seer pauses until your included credits reset.',
    {credits}
  );
}

function AmountCard({
  value,
  checked,
  onChange,
  children,
}: {
  checked: boolean;
  children: ReactNode;
  onChange: () => void;
  value: string;
}) {
  return (
    <ToggleCard
      variant="radio"
      name="seer-auto-load-amount"
      value={value}
      checked={checked}
      onChange={onChange}
      padding="md lg"
    >
      <Stack align="center" justify="center" gap="xs" height="100%">
        {children}
      </Stack>
    </ToggleCard>
  );
}

function DollarInput({
  cents,
  creditPriceCents,
  onChange,
  ...inputProps
}: {
  cents: number | null;
  creditPriceCents: number;
  /**
   * Called with null when the input is cleared.
   */
  onChange: (cents: number | null) => void;
  'aria-label'?: string;
  id?: string;
  placeholder?: string;
}) {
  return (
    <InputGroup>
      <InputGroup.LeadingItems disablePointerEvents>
        <Text variant="muted">$</Text>
      </InputGroup.LeadingItems>
      <InputGroup.Input
        {...inputProps}
        inputMode="numeric"
        value={cents === null ? '' : (cents / 100).toLocaleString()}
        onChange={e => {
          const dollars = parseWholeNumber(e.target.value);
          onChange(dollars === null ? null : dollars * 100);
        }}
      />
      {cents !== null && (
        <InputGroup.TrailingItems disablePointerEvents>
          <Text variant="muted">
            {tct('[credits] credits', {
              credits: Math.floor(cents / creditPriceCents).toLocaleString(),
            })}
          </Text>
        </InputGroup.TrailingItems>
      )}
    </InputGroup>
  );
}

const DueNow = styled(Flex)`
  border: ${p => p.theme.border.xl} solid ${p => p.theme.tokens.border.accent.vibrant};
`;

// Leaves the 432px of content the design has inside the modal's own padding.
const modalCss = css`
  width: 528px;
`;

export function openSeerAutoTopUpModal(options: AutoTopUpModalOptions) {
  openModal(deps => <AutoTopUpModal {...deps} {...options} />, {modalCss});
}
