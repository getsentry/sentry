import {td} from 'sentry/locale';

import eagerDescriptionsJson from './attributeSearchEagerDescriptions.generated.json';

/**
 * Descriptions of the conventions attributes that event, replay, feedback and
 * uptime search can show. Those search bars read descriptions while rendering
 * (the issue details one does on mount), so this subset stays in the main bundle
 * and reading it never starts the fetch of the full set.
 */
const eagerDescriptions: Record<string, string> = eagerDescriptionsJson;

let descriptions: Record<string, string> | undefined;
let pending: Promise<void> | undefined;

if (process.env.NODE_ENV === 'test') {
  // Specs read descriptions synchronously; bundlers drop this branch.
  descriptions = require('./attributeSearchDescriptions.generated.json');
}

/** Fetches the full set of `@sentry/conventions` attribute descriptions. */
function loadAttributeSearchDescriptions(): Promise<void> {
  if (descriptions) {
    return Promise.resolve();
  }
  pending ??= import('./attributeSearchDescriptions.generated.json').then(
    module => {
      descriptions = module.default;
    },
    () => {
      pending = undefined;
    }
  );
  return pending;
}

/**
 * Translated description of a conventions attribute. Outside the eager
 * subset it returns undefined, and starts the fetch, while the full set is not
 * loaded yet.
 */
export function getAttributeSearchDescription(key: string): string | undefined {
  if (Object.hasOwn(eagerDescriptions, key)) {
    // eslint-disable-next-line @sentry/no-static-translations -- conventions briefs
    return td(eagerDescriptions[key]!);
  }
  if (!descriptions) {
    void loadAttributeSearchDescriptions();
    return undefined;
  }
  if (!Object.hasOwn(descriptions, key)) {
    return undefined;
  }
  // eslint-disable-next-line @sentry/no-static-translations -- the same conventions briefs, loaded on demand
  return td(descriptions[key]!);
}
