import {platforms} from 'sentry/data/platforms';

// Deprecated platforms have no install docs to hand off to.
export const FRAMEWORKS = platforms.filter(platform => !platform.deprecated);
