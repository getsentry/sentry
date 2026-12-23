export const SUPPORTED_PROVIDERS = [
  'email',
  'slack',
  'slack_staging',
  'msteams',
  'push',
] as const;
export type SupportedProviders = (typeof SUPPORTED_PROVIDERS)[number];

type ProviderValue = 'always' | 'never';

type NotificationBaseObject = {
  id: string;
  scopeIdentifier: string;
  scopeType: string;
  type: string;
};

export type NotificationOptionsObject = NotificationBaseObject & {
  value: ProviderValue | 'subscribe_only' | 'committed_only';
};

export type NotificationProvidersObject = NotificationBaseObject & {
  provider: SupportedProviders;
  value: ProviderValue;
};

export interface DefaultSettings {
  providerDefaults: SupportedProviders[];
  typeDefaults: Record<string, ProviderValue>;
  // Replaces providerDefaults for these types.
  providerDefaultsByType?: Partial<Record<string, SupportedProviders[]>>;
}

export const NOTIFICATION_SETTINGS_TYPES = [
  'inbox',
  'alerts',
  'workflow',
  'deploy',
  'approval',
  'quota',
  'reports',
  'email',
  'spikeProtection',
  'brokenMonitors',
] as const;

// 'alerts' | 'workflow' ...
export type NotificationSettingsType = (typeof NOTIFICATION_SETTINGS_TYPES)[number];

export const NOTIFICATION_SETTINGS_PATHNAMES: Record<NotificationSettingsType, string> = {
  inbox: 'inbox',
  alerts: 'alerts',
  workflow: 'workflow',
  deploy: 'deploy',
  approval: 'approval',
  quota: 'quota',
  reports: 'reports',
  email: 'email',
  spikeProtection: 'spike-protection',
  brokenMonitors: 'broken-monitors',
};
