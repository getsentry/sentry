import {Fragment, useEffect, useState} from 'react';
import {useLocation, useNavigate, type To} from 'react-router';
import {ThemeProvider} from '@emotion/react';
import * as Sentry from '@sentry/react';
import Cookies from 'js-cookie';
import snakeCase from 'lodash/snakeCase';
import moment from 'moment-timezone';

import {Alert, type AlertProps} from '@sentry/scraps/alert';
import {Tag} from '@sentry/scraps/badge';
import {Button, LinkButton} from '@sentry/scraps/button';
import {Flex, Grid} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {openModal} from '@sentry/scraps/modal';
import {Heading} from '@sentry/scraps/text';
import {useInvertedTheme} from '@sentry/scraps/theme';

import {batchedPromptsCheck, promptsUpdate} from 'sentry/actionCreators/prompts';
import {t, tct} from 'sentry/locale';
import {ConfigStore} from 'sentry/stores/configStore';
import {GuideStore} from 'sentry/stores/guideStore';
import {DataCategory} from 'sentry/types/core';
import type {Organization} from 'sentry/types/organization';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {showIntercom} from 'sentry/utils/intercom';
import {promptIsDismissed} from 'sentry/utils/promptIsDismissed';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import * as qs from 'sentry/utils/url/qs';
import {useApi} from 'sentry/utils/useApi';

import {openTrialEndingModal} from 'getsentry/actionCreators/modal';
import type {EventType} from 'getsentry/components/addEventsCTA';
import {ProductTrialAlert} from 'getsentry/components/productTrial/productTrialAlert';
import {getProductForPath} from 'getsentry/components/productTrial/productTrialPaths';
import {makeLinkToOwnersAndBillingMembers} from 'getsentry/components/profiling/alerts';
import {BILLED_DATA_CATEGORY_INFO} from 'getsentry/constants';
import {useSubscription} from 'getsentry/hooks/useSubscription';
import {type BilledDataCategoryInfo, type Subscription} from 'getsentry/types';
import {
  getProductTrial,
  isBusinessTrial,
  trialPromptIsDismissed,
} from 'getsentry/utils/billing';
import {getCategoryInfoFromPlural} from 'getsentry/utils/dataCategory';
import {getPendoAccountFields} from 'getsentry/utils/pendo';
import {trackGetsentryAnalytics} from 'getsentry/utils/trackGetsentryAnalytics';

enum ModalType {
  PAST_DUE = 'past-due',
}

/**
 * how many days before the trial ends should we show the trial ending modal?
 */
const TRIAL_ENDING_DAY_WINDOW = 3;

function objectFromBilledCategories(callback: (c: BilledDataCategoryInfo) => any) {
  return Object.values(BILLED_DATA_CATEGORY_INFO).reduce(
    (acc, c) => {
      if (c.isBilledCategory) {
        acc[c.singular as EventType] = callback(c);
      }
      return acc;
    },
    {} as Record<EventType, any>
  );
}

type SuspensionModalProps = ModalRenderProps & {
  organization: Organization;
  subscription: Subscription;
};

function SuspensionModal({
  Header,
  Body,
  Footer,
  organization,
  subscription,
}: SuspensionModalProps) {
  useEffect(() => {
    trackGetsentryAnalytics('intercom_link.viewed', {
      organization,
      source: 'account-suspension',
    });
  }, [organization]);

  async function handleIntercomClick() {
    trackGetsentryAnalytics('intercom_link.clicked', {
      organization,
      source: 'account-suspension',
    });
    try {
      await showIntercom(organization.slug);
    } catch {
      const supportEmail = ConfigStore.get('supportEmail');
      if (supportEmail) {
        window.location.href = `mailto:${supportEmail}?subject=${window.encodeURIComponent('Account Suspension')}`;
      }
    }
  }

  return (
    <Fragment>
      <Header>
        <Heading as="h4">{'Action Required'}</Heading>
      </Header>
      <Body>
        <Alert.Container>
          <Alert variant="warning">{t('Your account has been suspended')}</Alert>
        </Alert.Container>
        <p>{t('Your account has been suspended with the following reason:')}</p>
        <ul>
          <li>
            <strong>{subscription.suspensionReason}</strong>
          </li>
        </ul>
        <p>
          {t(
            'Until this situation is resolved you will not be able to send events to Sentry. Please contact support if you have any questions or need assistance.'
          )}
        </p>
      </Body>
      <Footer>
        <Button onClick={handleIntercomClick}>{t('Contact Support')}</Button>
      </Footer>
    </Fragment>
  );
}

function getBillingDetailsTarget(organization: Organization) {
  return {
    pathname: normalizeUrl(`/settings/${organization.slug}/billing/details/`),
    search: qs.stringifySearch({referrer: 'banner-billing-failure'}),
  };
}

type NoticeModalProps = ModalRenderProps & {
  billingPermissions: boolean;
  organization: Organization;
  whichModal: ModalType;
};

function NoticeModal({
  Header,
  Body,
  Footer,
  closeModal,
  organization,
  whichModal,
  billingPermissions,
}: NoticeModalProps) {
  const navigate = useNavigate();
  const closeModalAndContinue = (link: To) => {
    closeModal();
    if (whichModal === ModalType.PAST_DUE) {
      trackGetsentryAnalytics('billing_failure.button_clicked', {
        organization,
        has_link: true,
        has_permissions: billingPermissions,
        referrer: 'modal-billing-failure',
      });
    }
    if (link === window.location.pathname) {
      return;
    }
    navigate(link);
  };

  const closeModalDoNotContinue = () => {
    closeModal();
    if (whichModal === ModalType.PAST_DUE) {
      trackGetsentryAnalytics('billing_failure.button_clicked', {
        organization,
        has_link: false,
        has_permissions: billingPermissions,
        referrer: 'modal-billing-failure',
      });
    }
  };

  const alertType = whichModal === ModalType.PAST_DUE ? 'danger' : 'warning';

  let subText: React.ReactNode;
  let body: React.ReactNode;
  let title: React.ReactNode;
  let link: To;
  let primaryButtonMessage: React.ReactNode;

  switch (whichModal) {
    case ModalType.PAST_DUE:
      title = t('Unable to bill your account');
      body = billingPermissions
        ? t(
            'There was an issue with your payment. Update your payment information to ensure uninterrupted access to Sentry.'
          )
        : t(
            'There was an issue with your payment. Please have the Org Owner or Billing Member update your payment information to ensure continued access to Sentry.'
          );
      link = billingPermissions
        ? getBillingDetailsTarget(organization)
        : makeLinkToOwnersAndBillingMembers(organization, 'past_due_modal-alert');
      primaryButtonMessage = billingPermissions
        ? t('Update Billing Details')
        : t('See Who Can Update');
      break;
    default:
  }

  return (
    <Fragment>
      <Header data-test-id={`modal-${whichModal}`}>
        <Heading as="h4">{t('Action Required')}</Heading>
      </Header>
      <Body>
        <Alert.Container>
          <Alert variant={alertType}>{title}</Alert>
        </Alert.Container>
        <p>{body}</p>
        {subText && <p>{subText}</p>}
      </Body>
      <Footer>
        <Button onClick={() => closeModalDoNotContinue()}>{t('Remind Me Later')}</Button>
        <Button
          variant="primary"
          onClick={() => closeModalAndContinue(link)}
          data-test-id="modal-continue-button"
        >
          {primaryButtonMessage}
        </Button>
      </Footer>
    </Fragment>
  );
}

type Props = {organization: Organization};

export function GSBanner({organization}: Props) {
  const subscription = useSubscription({organization});

  if (!subscription) {
    return null;
  }

  return <GSBannerContent organization={organization} subscription={subscription} />;
}

function GSBannerContent({
  organization,
  subscription,
}: Props & {subscription: Subscription}) {
  const api = useApi();
  const location = useLocation();
  // assume dismissed until we've checked the backend
  const [deactivatedMemberDismissed, setDeactivatedMemberDismissed] = useState(true);
  const [productTrialDismissed, setProductTrialDismissed] = useState<
    Record<EventType, boolean>
  >(() => objectFromBilledCategories(() => true));

  const trialEndMoment = moment().add(TRIAL_ENDING_DAY_WINDOW, 'days');
  const hasBillingPerms = organization?.access?.includes('org:billing');

  useEffect(() => {
    async function run() {
      initializePendo().catch(Sentry.captureException);
      if (organization.access.length > 0) {
        tryTriggerTrialEndingModal();
        tryTriggerSuspendedModal();
        tryTriggerNoticeModal();
      }
      await checkPrompts();
    }
    run();
    // eslint-disable-next-line react-hooks/exhaustive-deps, react/exhaustive-effect-dependencies
  }, []);

  async function initializePendo() {
    if (!window.pendo || typeof window.pendo.initialize !== 'function') {
      return;
    }
    try {
      const data = await api.requestPromise(
        getApiUrl('/organizations/$organizationIdOrSlug/pendo-details/', {
          path: {organizationIdOrSlug: organization.slug},
        })
      );

      const user = ConfigStore.get('user');
      // if there is a current guide active, delay Pendo until it's done
      // if no current active guide, can just start Pendo
      // TODO: should delay Pendo if there is any popup at all that's blocking and not just guides
      const guideIsActive = !!GuideStore.getState().currentGuide;
      window.pendo.initialize({
        guides: {delay: guideIsActive},
        visitor: {
          id: `${organization.id}.${user.id}`, // need uniqueness per org per user
          userId: user.id,
          role: organization.orgRole,
          isDarkMode: ConfigStore.get('theme') === 'dark',
          ...data.userDetails,
        },

        account: {
          id: organization.id,
          ...getPendoAccountFields(subscription, organization),
          ...data.organizationDetails,
        },
      });
    } catch (err) {
      // server will catch any 500 errors that need attention
      return;
    }
  }

  function tryTriggerTrialEndingModal() {
    const trialEndingWindow = [moment(), trialEndMoment] as const;

    // Only show the trial notice if the user is on a business plan trial
    // Performance trials would require different content not currently supported
    const showTrialEndedNotice =
      !subscription.hasDismissedTrialEndingNotice &&
      subscription.canSelfServe &&
      isBusinessTrial(subscription) &&
      moment(subscription.trialEnd).isBetween(...trialEndingWindow);

    if (!showTrialEndedNotice) {
      return;
    }

    openTrialEndingModal({organization});
  }

  function tryTriggerSuspendedModal() {
    if (!subscription.isSuspended) {
      return;
    }

    openModal(props => (
      <SuspensionModal
        {...props}
        organization={organization}
        subscription={subscription}
      />
    ));
  }

  function tryTriggerNoticeModal() {
    const whichModal =
      subscription.isPastDue && subscription.canSelfServe ? ModalType.PAST_DUE : null;

    if (whichModal === null) {
      return;
    }

    const cookie = Cookies.get('gsb');

    // Did they already see the modal?
    if (cookie?.split(',').includes(subscription.slug)) {
      return;
    }

    const modalAnalytics = {[ModalType.PAST_DUE]: 'past_due_modal.seen'} as const;

    const eventKey = modalAnalytics[whichModal];
    const billingPermissions = hasBillingPerms;

    if (eventKey) {
      trackGetsentryAnalytics(eventKey, {organization, subscription});
    }
    if (eventKey === 'past_due_modal.seen') {
      trackGetsentryAnalytics('billing_failure.displayed_banner', {
        organization,
        has_permissions: billingPermissions,
        referrer: 'banner-billing-failure',
      });
    }

    const onClose = () => {
      let value = subscription.slug;
      if (cookie && !cookie.includes(value)) {
        value = `${cookie},${value}`;
      }
      const expires = new Date();
      expires.setDate(expires.getDate() + 1);
      document.cookie = `gsb=${value}; expires=${expires.toUTCString()}; path=/`;
    };

    openModal(
      props => (
        <NoticeModal {...props} {...{organization, whichModal, billingPermissions}} />
      ),
      {onClose}
    );
  }

  async function checkPrompts() {
    if (!subscription.planDetails) {
      return;
    }

    const category_product_trial_prompts: string[] = [];

    Object.values(BILLED_DATA_CATEGORY_INFO)
      .filter(
        categoryInfo =>
          categoryInfo.isBilledCategory &&
          subscription.planDetails.categories.includes(categoryInfo.plural)
      )
      .forEach(categoryInfo => {
        const snakeCasePlural = snakeCase(categoryInfo.plural);
        if (categoryInfo.canProductTrial) {
          category_product_trial_prompts.push(`${snakeCasePlural}_product_trial_alert`);
        }
      });

    try {
      const checkResults = await batchedPromptsCheck(
        api,
        [
          'deactivated_member_alert',

          // product trial alerts
          ...category_product_trial_prompts,
        ],
        {organization}
      );

      // not billing related prompt checks
      setDeactivatedMemberDismissed(
        promptIsDismissed(checkResults.deactivated_member_alert!)
      );
      setProductTrialDismissed(
        objectFromBilledCategories(c =>
          trialPromptIsDismissed(
            checkResults[`${snakeCase(c.plural)}_product_trial_alert`]!,
            subscription
          )
        )
      );
    } catch (error) {
      // A RequestError without a status means the fetch itself failed (offline,
      // blocked request, page unload). That's not actionable, so let the check
      // fail silently.
      if (error instanceof RequestError && error.status === undefined) {
        return;
      }
      // let check fail but capture exception
      Sentry.captureException(error);
    }
  }

  function handleSnoozeMemberDeactivatedAlert() {
    promptsUpdate(api, {
      organization,
      feature: 'deactivated_member_alert',
      status: 'snoozed',
    });

    setDeactivatedMemberDismissed(true);

    trackGetsentryAnalytics('deactivated_member_alert.snoozed', {
      organization,
      subscription,
    });
  }

  function handleUpgradeLinkClick() {
    trackGetsentryAnalytics('deactivated_member_alert.upgrade_link_clicked', {
      organization,
      subscription,
    });
  }

  function renderProductTrialAlerts() {
    const productPath = getProductForPath(subscription, location.pathname);
    if (!productPath) {
      return null;
    }

    return productPath.categories
      .map((category: DataCategory) => {
        const categoryInfo = getCategoryInfoFromPlural(category);
        const categorySnakeCase = snakeCase(category);
        const isDismissed = productTrialDismissed[categoryInfo?.singular as EventType];
        const trial = getProductTrial(subscription.productTrials ?? null, category);
        return trial && !isDismissed ? (
          <ProductTrialAlert
            key={`${category}-product-trial-alert`}
            trial={trial}
            subscription={subscription}
            organization={organization}
            product={productPath.product}
            api={api}
            onDismiss={() => {
              promptsUpdate(api, {
                organization,
                feature: `${categorySnakeCase}_product_trial_alert`,
                status: 'snoozed',
              });
              setProductTrialDismissed({
                ...productTrialDismissed,
                [categoryInfo?.singular as EventType]: true,
              });
            }}
          />
        ) : null;
      })
      .filter(Boolean);
  }

  /**
   * Alert priority:
   * 1. Past due alert
   * 2. Overage alerts
   * 3. Member disabled alerts
   */

  // TODO: Clean up render function
  if (subscription.isPastDue && subscription.canSelfServe) {
    const billingPermissions = hasBillingPerms;
    const membersPageUrl = makeLinkToOwnersAndBillingMembers(
      organization,
      'past_due_banner-alert'
    );
    const addButtonAnalytics = () => {
      trackGetsentryAnalytics('billing_failure.button_clicked', {
        organization,
        has_permissions: billingPermissions,
        referrer: 'banner-billing-failure',
      });
    };

    return (
      <Alert.Container>
        <Alert
          system
          variant="danger"
          data-test-id="banner-alert-past-due"
          trailingItems={
            <Flex align="center" height="100%">
              <Tag variant="danger">{t('Action Required')}</Tag>
            </Flex>
          }
        >
          {billingPermissions
            ? tct(
                'There was an issue with your payment. [updateUrl:Update your payment information] to ensure uninterrupted access to Sentry.',
                {
                  updateUrl: (
                    <LinkButton
                      to={getBillingDetailsTarget(organization)}
                      size="zero"
                      variant="secondary"
                      aria-label={t('Update payment information')}
                      onClick={addButtonAnalytics}
                    />
                  ),
                }
              )
            : tct(
                'There was an issue with your payment. Please have the [updateUrl: Org Owner or Billing Member] update your payment information to ensure continued access to Sentry.',
                {
                  updateUrl: (
                    <LinkButton
                      to={membersPageUrl}
                      size="zero"
                      variant="secondary"
                      aria-label={t('Org Owner or Billing Member')}
                      onClick={addButtonAnalytics}
                    />
                  ),
                }
              )}
        </Alert>
      </Alert.Container>
    );
  }

  const productTrialAlerts = renderProductTrialAlerts();

  const {membersDeactivatedFromLimit} = subscription;
  const isOverMemberLimit = membersDeactivatedFromLimit > 0;

  // if there are deactivated members, than anyone who doesn't have org:billing will be
  // prevented from accessing this view anyways cause they will be deactivated
  if (isOverMemberLimit && !deactivatedMemberDismissed && hasBillingPerms) {
    const wrappedNumber = <strong>{membersDeactivatedFromLimit}</strong>;
    // only disabling members if the plan allows exactly one member
    return (
      <Fragment>
        {productTrialAlerts && productTrialAlerts.length > 0 && productTrialAlerts}
        <Alert.Container>
          <InvertedAlert
            trailingItems={
              <Grid flow="column" align="center" gap="md">
                <LinkButton
                  to={{
                    pathname: `/checkout/${organization.slug}/`,
                    search: qs.stringifySearch({referrer: 'deactivated_member_header'}),
                  }}
                  onClick={handleUpgradeLinkClick}
                  size="xs"
                  variant="primary"
                >
                  {t('Upgrade')}
                </LinkButton>
                <Button
                  onClick={handleSnoozeMemberDeactivatedAlert}
                  size="xs"
                  variant="secondary"
                  tooltipProps={{
                    title: t(
                      'You can also resolve this warning by removing the deactivated members from your organization'
                    ),
                  }}
                >
                  {t('Snooze')}
                </Button>
              </Grid>
            }
          >
            {tct(
              '[firstSentence] [middleSentence] Upgrade your plan to increase your limit.',
              {
                firstSentence:
                  subscription.totalLicenses === 1
                    ? t('Your plan is limited to one user.')
                    : tct('Your plan is limited to [totalLicenses] users.', {
                        totalLicenses: subscription.totalLicenses,
                      }),
                middleSentence:
                  membersDeactivatedFromLimit === 1
                    ? tct('[wrappedNumber] member has been deactivated.', {wrappedNumber})
                    : tct('[wrappedNumber] members have been deactivated.', {
                        wrappedNumber,
                      }),
              }
            )}
          </InvertedAlert>
        </Alert.Container>
      </Fragment>
    );
  }

  return productTrialAlerts ?? null;
}

function InvertedAlert(props: Omit<AlertProps, 'system' | 'variant'>) {
  const invertedTheme = useInvertedTheme();

  return (
    <ThemeProvider theme={invertedTheme}>
      <Alert system variant="info" {...props} />
    </ThemeProvider>
  );
}
