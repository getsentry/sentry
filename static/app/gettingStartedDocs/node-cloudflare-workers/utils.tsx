import type {
  BasePlatformOptions,
  DocsParams,
} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {t} from 'sentry/locale';

// The date whose Cloudflare runtime defaults the snippets opt into. Today's date
// gives a new project the newest defaults, and any date from 2024-09-23 on gives
// `nodejs_compat` the full Node.js API surface the SDK needs.
export const getCompatibilityDate = () => new Date().toISOString().slice(0, 10);

export enum CloudflareSetupType {
  // The Cloudflare CLI (`cf`) with version 2 of the Cloudflare Vite plugin and `cloudflare.config.ts`.
  VITE = 'vite',
  // Version 1 of the Cloudflare Vite plugin with a wrangler config, deployed with Wrangler.
  VITE_WRANGLER = 'vite-wrangler',
  // Wrangler without Vite, the handler is wrapped with `withSentry` by hand.
  MANUAL = 'manual',
  PAGES = 'pages',
}

export const platformOptions = {
  setupType: {
    label: t('Setup Type'),
    defaultValue: CloudflareSetupType.VITE,
    items: [
      {label: t('Workers (Cloudflare CLI)'), value: CloudflareSetupType.VITE},
      {label: t('Workers (Vite and Wrangler)'), value: CloudflareSetupType.VITE_WRANGLER},
      {label: t('Workers (Wrangler)'), value: CloudflareSetupType.MANUAL},
      {label: t('Pages'), value: CloudflareSetupType.PAGES},
    ],
  },
} satisfies BasePlatformOptions;

export type PlatformOptions = typeof platformOptions;
export type Params = DocsParams<PlatformOptions>;

export function isCfSetup(params: Params) {
  return params.platformOptions.setupType === CloudflareSetupType.VITE;
}

export function isViteSetup(params: Params) {
  return (
    params.platformOptions.setupType === CloudflareSetupType.VITE ||
    params.platformOptions.setupType === CloudflareSetupType.VITE_WRANGLER
  );
}

export function isPagesSetup(params: Params) {
  return params.platformOptions.setupType === CloudflareSetupType.PAGES;
}
