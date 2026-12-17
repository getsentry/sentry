import type {MessagingIntegrationAnalyticsView} from 'sentry/components/messagingIntegrations/setupMessagingIntegrationButton';
import type {IntegrationType, SentryAppStatus} from 'sentry/types/integrations';

import type {PlatformEventParameters} from './platformAnalyticsEvents';
import {platformEventMap} from './platformAnalyticsEvents';

export type IntegrationView = {
  // `view` identifies the flow or surface; `variant` identifies whether that flow
  // uses the SCM or legacy experience.
  variant?: 'scm' | 'legacy';
  view?:
    | MessagingIntegrationAnalyticsView
    | 'external_install'
    | 'legacy_integrations'
    | 'plugin_details'
    | 'integrations_directory'
    | 'integrations_directory_integration_detail'
    | 'stacktrace_link'
    | 'stacktrace_issue_details'
    | 'onboarding'
    | 'project_creation'
    | 'developer_settings'
    | 'new_integration_modal'
    | 'post_payment_setup'
    | 'seer_explorer_connect_scm'
    | 'seer_explorer_connect_scm_link'
    | 'seer_onboarding_github'
    | 'test_analytics_onboarding'
    | 'test_analytics_org_selector';
};

type SingleIntegrationEventParams = {
  integration: string; // the slug
  integration_type: IntegrationType;
  already_installed?: boolean;
  // include the status since people might do weird things testing unpublished integrations
  integration_status?: SentryAppStatus;
  integration_tab?: 'configurations' | 'overview' | 'features';
  plan?: string;
  referrer?: string;
} & IntegrationView;

// Required on install events so the data team can filter SCM connections
// without maintaining a slug list in queries. Derived via isScmProvider() from
// provider.metadata.features for first-party integrations; explicitly `false`
// for sentry_app, plugin, and doc_integration types. Made required (not
// optional) so the type checker catches any new install call site that
// forgets to set it.
type IntegrationInstallEventParams = SingleIntegrationEventParams & {is_scm: boolean};

type MultipleIntegrationsEventParams = {integrations_installed: number} & IntegrationView;

export type IntegrationSetupCtaViewedParams = {
  integration: 'messaging' | 'github';
} & IntegrationView;

type IntegrationSearchEventParams = {
  num_results: number;
  search_term: string;
} & IntegrationView;

type IntegrationCategorySelectEventParams = {category: string} & IntegrationView;

type IntegrationServerlessFunctionsViewedParams = {
  num_functions: number;
} & SingleIntegrationEventParams;

type IntegrationServerlessFunctionActionParams = {
  action: 'enable' | 'disable' | 'updateVersion';
} & SingleIntegrationEventParams;

type IntegrationInstallationInputValueChangeEventParams = {
  field_name: string;
} & SingleIntegrationEventParams;

type ProjectOwnershipModalParams = {
  page: 'issue_details' | 'project_settings';
  net_change?: number;
};

type SentryAppTemplateAppliedParams = {template: string; referrer?: string};

// Event key to payload mappings
export type IntegrationEventParameters = {
  'integrations.cloudformation_link_clicked': SingleIntegrationEventParams;
  'integrations.details_viewed': SingleIntegrationEventParams;
  'integrations.directory_category_selected': IntegrationCategorySelectEventParams;
  'integrations.directory_item_searched': IntegrationSearchEventParams;
  'integrations.index_viewed': MultipleIntegrationsEventParams;
  'integrations.install_modal_auto_opened': SingleIntegrationEventParams;
  'integrations.install_modal_opened': SingleIntegrationEventParams;
  'integrations.installation_cancelled': IntegrationInstallEventParams;
  'integrations.installation_complete': IntegrationInstallEventParams;
  'integrations.installation_failed': IntegrationInstallEventParams;
  'integrations.installation_input_value_changed': IntegrationInstallationInputValueChangeEventParams;
  'integrations.installation_start': IntegrationInstallEventParams;
  'integrations.integration_tab_clicked': SingleIntegrationEventParams;
  'integrations.integration_viewed': SingleIntegrationEventParams;
  'integrations.request_install': SingleIntegrationEventParams;
  'integrations.resolve_now_clicked': SingleIntegrationEventParams;
  'integrations.sentry_app_template_applied': SentryAppTemplateAppliedParams;
  'integrations.serverless_function_action': IntegrationServerlessFunctionActionParams;
  'integrations.serverless_functions_viewed': IntegrationServerlessFunctionsViewedParams;
  'integrations.setup_cta_viewed': IntegrationSetupCtaViewedParams;
  'integrations.uninstall_clicked': SingleIntegrationEventParams;
  'integrations.uninstall_completed': SingleIntegrationEventParams;
  'project_ownership.modal_opened': ProjectOwnershipModalParams;
  'project_ownership.saved': ProjectOwnershipModalParams;
} & PlatformEventParameters;

type IntegrationAnalyticsKey = keyof IntegrationEventParameters;

// Event key to name mappings
export const integrationEventMap: Record<IntegrationAnalyticsKey, string> = {
  'integrations.install_modal_opened': 'Integrations: Install Modal Opened',
  'integrations.install_modal_auto_opened': 'Integrations: Install Modal Auto Opened',
  'integrations.integration_viewed': 'Integrations: Integration Viewed',
  'integrations.installation_start': 'Integrations: Installation Start',
  'integrations.installation_complete': 'Integrations: Installation Complete',
  'integrations.installation_cancelled': 'Integrations: Installation Cancelled',
  'integrations.installation_failed': 'Integrations: Installation Failed',
  'integrations.uninstall_clicked': 'Integrations: Uninstall Clicked',
  'integrations.uninstall_completed': 'Integrations: Uninstall Completed',
  'integrations.integration_tab_clicked': 'Integrations: Integration Tab Clicked',
  'integrations.resolve_now_clicked': 'Integrations: Resolve Now Clicked',
  'integrations.request_install': 'Integrations: Request Install',
  'integrations.details_viewed': 'Integrations: Details Viewed',
  'integrations.index_viewed': 'Integrations: Index Page Viewed',
  'integrations.directory_item_searched': 'Integrations: Directory Item Searched',
  'integrations.directory_category_selected': 'Integrations: Directory Category Selected',
  'integrations.serverless_functions_viewed': 'Integrations: Serverless Functions Viewed',
  'integrations.installation_input_value_changed':
    'Integrations: Installation Input Value Changed',
  'integrations.sentry_app_template_applied': 'Integrations: Sentry App Template Applied',
  'integrations.setup_cta_viewed': 'Integrations: Setup CTA Viewed',
  'integrations.serverless_function_action': 'Integrations: Serverless Function Action',
  'integrations.cloudformation_link_clicked': 'Integrations: CloudFormation Link Clicked',
  'project_ownership.modal_opened': 'Project Ownership: Modal Opened',
  'project_ownership.saved': 'Project Ownership: Saved',
  ...platformEventMap,
};
