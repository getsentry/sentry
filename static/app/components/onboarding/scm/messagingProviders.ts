/**
 * The curated set of messaging providers that onboarding offers for issue
 * alerts. Slack, Discord, and Microsoft Teams only — PagerDuty and other
 * on-call providers are out of scope.
 */
export const SCM_MESSAGING_PROVIDER_KEYS = ['slack', 'discord', 'msteams'] as const;

export type ScmMessagingProviderKey = (typeof SCM_MESSAGING_PROVIDER_KEYS)[number];
