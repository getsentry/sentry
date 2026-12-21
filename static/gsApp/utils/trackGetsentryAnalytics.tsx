import type {FieldValue} from 'sentry/components/forms/model';
import type {SeerOutOfCreditsReason} from 'sentry/components/seer/outOfCredits/seerOutOfCreditsCta';
import type {DataCategory} from 'sentry/types/core';
import type {Organization} from 'sentry/types/organization';
import {makeAnalyticsFunction} from 'sentry/utils/analytics/makeAnalyticsFunction';
import type {SeerCreditDenialReason} from 'sentry/utils/seer/useSeerCreditCheck';

import type {EventType} from 'getsentry/components/addEventsCTA';
import type {SeerOutOfCreditsEscalation} from 'getsentry/components/ai/seerOutOfCreditsNotice';
import type {AddOnCategory, CheckoutType, Subscription} from 'getsentry/types';
import type {SetupTaskKey} from 'getsentry/views/amCheckout/postPaymentSetup/setupTasks';

type HasSub = {subscription: Subscription};
type QuotaAlert = {event_types: string; is_warning: boolean; source?: string} & HasSub;
type UpsellProvider = {
  action: string;
  can_trial: boolean;
  has_billing_scope: boolean;
  showed_confirmation: boolean;
  source: string;
} & HasSub;
type Checkout = {plan: string; checkoutType?: CheckoutType} & HasSub;
type BusinessLanding = HasSub & {source?: string};
type AddEventCTA = HasSub & {action: string; source: string; event_types?: string};
type BillingInfoUpdateEvent = {referrer?: string};
type ManualPaymentEvent = BillingInfoUpdateEvent;

type OnDemandBudgetStrategy = 'per_category' | 'shared';

type OnDemandCategory = `${EventType}_budget` | `previous_${EventType}_budget`; // for whatever reason, we used singular category names historically :( so we use EventType to retain that

type OnDemandBudgetUpdate = Partial<Record<OnDemandCategory, number>> & {
  previous_strategy: OnDemandBudgetStrategy;
  previous_total_budget: number;
  strategy: OnDemandBudgetStrategy;
  total_budget: number;
};

type SeerCreditsNoticeEvent = {
  denial_reason: SeerCreditDenialReason | null;
  escalation: SeerOutOfCreditsEscalation;
  reason: SeerOutOfCreditsReason;
};

export type ProductUnavailableUpsellAlert = {
  action: 'update_plan' | 'manage_subscription' | 'request_update';
  has_performance: boolean;
  has_session_replay: boolean;
};

export type GetsentryEventParameters = {
  'add_event_cta.clicked_cta': AddEventCTA;
  'am_checkout.viewed': HasSub;
  'billing_details.updated_cc': BillingInfoUpdateEvent;
  'billing_failure.button_clicked': {
    has_link?: boolean;
    has_permissions?: boolean;
    referrer?: string;
  };
  'billing_failure.displayed_banner': {has_permissions?: boolean; referrer?: string};
  'billing_failure.paid_now': ManualPaymentEvent;
  'billing_failure.updated_cc': BillingInfoUpdateEvent;
  'business_landing.clicked': BusinessLanding & {type: string};
  'business_landing.clicked_compare': BusinessLanding;
  'business_landing.closed': BusinessLanding & {closing_feature: string};
  'business_landing.viewed': BusinessLanding & {
    initial_feature: string;
    has_permissions?: boolean;
  };
  'checkout.data_slider_changed': {data_type: string; quantity: number};
  // no sub here;
  'checkout.data_sliders_viewed': Record<PropertyKey, unknown>;
  'checkout.exit': HasSub;
  'checkout.ondemand_budget.turned_off': Record<PropertyKey, unknown>;
  'checkout.ondemand_budget.update': OnDemandBudgetUpdate;
  'checkout.payg_changed': {cents: number; method?: 'button' | 'textbox'} & Checkout;
  'checkout.transactions_upgrade': {
    previous_transactions: number;
    transactions: number;
  } & Checkout;
  'checkout.updated_billing_details': BillingInfoUpdateEvent;
  'checkout.updated_cc': BillingInfoUpdateEvent;
  // no sub here
  'checkout.upgrade': {
    previous_plan: string;
    categories?: Partial<
      Record<
        DataCategory,
        {previous_reserved: number | undefined; reserved: number | undefined}
      >
    >;
  } & Partial<Record<DataCategory | `previous_${DataCategory}`, number | undefined>> &
    Checkout;
  'checkout_success.viewed': {
    is_eligible: boolean;
    is_immediate_charge: boolean;
    previous_plan: string;
    arm?: string;
    can_install_integrations?: boolean;
    can_invite?: boolean;
    plan?: string;
    total_members?: number | null;
  };
  'data_consent_modal.learn_more': Record<PropertyKey, unknown>;
  'data_consent_priority.viewed': Record<PropertyKey, unknown>;
  'data_consent_settings.updated': {setting: string; value: FieldValue};
  'deactivated_member_alert.snoozed': HasSub;
  'deactivated_member_alert.upgrade_link_clicked': HasSub;
  'disabled_member_view.clicked_leave_org': HasSub;
  'disabled_member_view.clicked_upgrade_request': HasSub;
  'disabled_member_view.loaded': HasSub;
  'gen_ai_consent.in_drawer_clicked': Record<PropertyKey, unknown>;
  'growth.clicked_enter_sandbox': {scenario: string};
  'growth.onboarding_clicked_need_help': {source?: string};
  'growth.onboarding_clicked_upgrade': {source?: string};
  'growth.upgrade_or_trial.clicked': {action: string; source: string} & HasSub;
  'growth.upsell_feature.cancelled': UpsellProvider;
  'growth.upsell_feature.clicked': UpsellProvider;
  'growth.upsell_feature.confirmed': UpsellProvider;
  'intercom_link.clicked': {source?: string};
  'intercom_link.viewed': {source?: string};
  'learn_more_link.clicked': {source?: string};
  'ondemand_budget_modal.ondemand_budget.turned_off': Record<PropertyKey, unknown>;
  'ondemand_budget_modal.ondemand_budget.update': OnDemandBudgetUpdate;
  'partner_billing_migration.checkout.completed': {
    applyNow: boolean;
    daysLeft: number;
    partner: undefined | string;
  } & HasSub;
  'past_due_modal.seen': HasSub;
  'payg_inline_form.ondemand_budget.turned_off': Record<PropertyKey, unknown>;
  'payg_inline_form.ondemand_budget.update': OnDemandBudgetUpdate;
  'performance.quota_exceeded_alert.displayed': {
    referrer: string;
    traceItemDataset: string;
  };
  'post_payment_setup.learn_more_clicked': {task: SetupTaskKey};
  'post_payment_setup.viewed': {total_members: number | null};
  'power_icon.clicked': {source?: string} & HasSub;
  'product_trial.clicked_snooze': QuotaAlert;
  'product_unavailable_upsell_alert.viewed': ProductUnavailableUpsellAlert;
  'product_unavailable_upsell_alert_button.clicked': ProductUnavailableUpsellAlert;
  'quota_alert.clicked_snooze': QuotaAlert;
  'seer_credits.auto_reload_saved': {
    change: 'turned_on' | 'turned_off' | 'updated';
    enabled: boolean;
    result: 'success' | 'error';
    source?: string;
  };
  'seer_credits.notice_viewed': SeerCreditsNoticeEvent;
  'spend_allocations.open_form': {create_or_edit: string} & HasSub;
  'spend_allocations.submit': {create_or_edit: string} & HasSub;
  'subscription_page.download_reports.clicked': {
    reportType: 'summary' | 'project_breakdown';
  };
  'subscription_page.usage_overview.row_clicked': (
    | {dataCategory: DataCategory}
    | {addOnCategory: AddOnCategory}
  ) &
    HasSub;
  'subscription_page.usage_overview.transform_changed': {transform: string} & HasSub;
  'subscription_page.usagelog_filter.clicked': {selection: string};
  'trial_ended_notice.dismissed_understood': HasSub;
  'upgrade_now.modal.manage_sub': UpdateProps;
  'upgrade_now.modal.update_now': UpdateProps & {has_price_change: undefined | boolean};
  'upgrade_now.modal.viewed': UpdateProps & {has_price_change: undefined | boolean};
};

export type AM2UpdateSurfaces =
  | 'metrics'
  | 'profiling'
  | 'replay_project_creation'
  | 'subscription_page';
type UpdateProps = Pick<Subscription, 'canSelfServe' | 'channel'> & {
  has_billing_scope: boolean;
  surface: AM2UpdateSurfaces;
};

export type GetsentryEventKey = keyof GetsentryEventParameters;

const GETSENTRY_EVENT_MAP: Record<GetsentryEventKey, string> = {
  'power_icon.clicked': 'Clicked Power Icon',
  'growth.clicked_enter_sandbox': 'Growth: Clicked Enter Sandbox',
  'growth.onboarding_clicked_need_help': 'Growth: Onboarding Clicked Need Help',
  'growth.onboarding_clicked_upgrade': 'Growth: Onboarding Clicked Upgrade',
  'growth.upgrade_or_trial.clicked': 'Growth: Upgrade or Trial Clicked',
  'growth.upsell_feature.confirmed': 'Growth: Upsell Feature Modal Confirmed',
  'growth.upsell_feature.cancelled': 'Growth: Upsell Feature Modal Cancelled',
  'growth.upsell_feature.clicked': 'Growth: Upsell Feature Clicked',
  'quota_alert.clicked_snooze': 'Quota Alert: Clicked Snooze',
  'product_trial.clicked_snooze': 'Quota Alert: Clicked Snooze',
  'performance.quota_exceeded_alert.displayed':
    'Performance: Quota Exceeded Alert Displayed',
  'trial_ended_notice.dismissed_understood': 'Trial Ended Notice: Dismissed understood',
  'past_due_modal.seen': 'Past Due Modal Seen',
  'deactivated_member_alert.snoozed': 'Deactivated Member Alert: Snoozed',
  'deactivated_member_alert.upgrade_link_clicked':
    'Deactivated Member Alert: Upgrade Link Clicked',
  'business_landing.clicked_compare': 'Clicked Compare Plans on Business Landing',
  'business_landing.clicked': 'Clicked Business Landing',
  'business_landing.viewed': 'Viewed Business Landing',
  'business_landing.closed': 'Closed Business Landing',
  'am_checkout.viewed': 'AM Checkout: Viewed',
  'checkout.payg_changed': 'Checkout: Pay As You Go Budget Changed',
  'checkout.data_slider_changed': 'Checkout: Data Slider Changed',
  'checkout.data_sliders_viewed': 'Checkout: Data Slider Viewed',
  'checkout.exit': 'Checkout: Back to Subscription Overview',
  'checkout.upgrade': 'Application: Upgrade',
  'checkout_success.viewed': 'Checkout Success: Viewed',
  'post_payment_setup.learn_more_clicked': 'Post Payment Setup: Learn More Clicked',
  'post_payment_setup.viewed': 'Post Payment Setup: Viewed',
  'checkout.updated_cc': 'Checkout: Updated CC',
  'checkout.updated_billing_details': 'Checkout: Updated billing details',
  'checkout.transactions_upgrade': 'Application: Transactions Upgrade',
  'billing_details.updated_cc': 'Billing Details: Updated CC',
  'billing_failure.displayed_banner': 'Billing Failure: Displayed Banner',
  'billing_failure.button_clicked': 'Billing Failure: Button Clicked',
  'billing_failure.paid_now': 'Billing Failure: Paid Now',
  'billing_failure.updated_cc': 'Billing Failure: Updated CC',
  'add_event_cta.clicked_cta': 'Add Event CTA: Clicked CTA',
  'subscription_page.usagelog_filter.clicked': 'Usage Log Filter: Clicked',
  'subscription_page.download_reports.clicked':
    'Subscription Page: Download Reports Clicked',
  'disabled_member_view.loaded': 'Disabled Member View: Loaded',
  'disabled_member_view.clicked_upgrade_request':
    'Disabled Member View: Clicked Upgrade Request',
  'disabled_member_view.clicked_leave_org': 'Disabled Member View: Clicked Leave Org',
  'ondemand_budget_modal.ondemand_budget.turned_off': 'Disabled PAYG Budget',
  'ondemand_budget_modal.ondemand_budget.update': 'Update PAYG Budget',
  'payg_inline_form.ondemand_budget.turned_off':
    'PAYG In-line Form: Disabled PAYG Budget',
  'payg_inline_form.ondemand_budget.update': 'PAYG In-line Form: Update PAYG Budget',
  'checkout.ondemand_budget.turned_off': 'Checkout: Disabled PAYG Budget',
  'checkout.ondemand_budget.update': 'Checkout: Update PAYG Budget',
  'product_unavailable_upsell_alert.viewed': 'Product Unavailable Upsell: Viewed Alert',
  'product_unavailable_upsell_alert_button.clicked':
    'Product Unavailable Upsell: Clicked Alert Button',
  'upgrade_now.modal.manage_sub': 'Upgrade Now Modal: Viewed Checkout',
  'upgrade_now.modal.update_now': 'Upgrade Now Modal: Clicked Update Now',
  'upgrade_now.modal.viewed': 'Upgrade Now Modal: Viewed Modal',
  'intercom_link.clicked': 'Intercom Link Clicked',
  'intercom_link.viewed': 'Intercom Link Viewed',
  'learn_more_link.clicked': 'Learn More Link Clicked',
  'seer_credits.auto_reload_saved': 'Seer Credits: Auto-reload Saved',
  'seer_credits.notice_viewed': 'Seer Credits: Notice Viewed',
  'spend_allocations.open_form': 'Spend Allocations: Form Opened',
  'spend_allocations.submit': 'Spend Allocations: Form Submitted',
  'data_consent_modal.learn_more': 'Data Consent Modal: Learn More',
  'data_consent_settings.updated': 'Data Consent Settings: Updated',
  'data_consent_priority.viewed': 'Data Consent Priority: Viewed',
  'partner_billing_migration.checkout.completed':
    'Partner Billing Migration: Migration Completed',
  'gen_ai_consent.in_drawer_clicked': 'Gen AI Consent: Clicked In Drawer',
  'subscription_page.usage_overview.row_clicked':
    'Subscription Page: Usage Overview Row Clicked',
  'subscription_page.usage_overview.transform_changed':
    'Subscription Page: Usage Overview Transform Changed',
};

export const trackGetsentryAnalytics = makeAnalyticsFunction<
  GetsentryEventParameters,
  {organization: Organization}
>(GETSENTRY_EVENT_MAP);
