import {backend, frontend, mobile} from 'sentry/data/platformCategories';
import type {PlatformKey} from 'sentry/types/platform';

export const BACKEND_PLATFORMS: PlatformKey[] = [...backend];

// Mirrors `FRONTEND` in src/sentry/utils/platform_categories.py, except shared platforms are removed
export const FRONTEND_PLATFORMS: PlatformKey[] = frontend.filter(
  platform =>
    // Next, Remix and Sveltekit have both, frontend and backend transactions.
    !['javascript-nextjs', 'javascript-remix', 'javascript-sveltekit'].includes(platform)
);

// Mirrors `MOBILE` in src/sentry/utils/platform_categories.py
export const MOBILE_PLATFORMS: PlatformKey[] = [...mobile];
