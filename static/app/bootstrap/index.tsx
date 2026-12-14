import type {ApiResult, ResponseMeta} from 'sentry/types/api';
import type {Organization} from 'sentry/types/organization';
import type {Config, PreloadRequestName, PreloadRequestResult} from 'sentry/types/system';
import {extractSlug, getDevUiOrganizationSlug} from 'sentry/utils/extractSlug';
import {getThemeDark} from 'sentry/utils/getThemeDark';
import {shouldPreloadData} from 'sentry/utils/shouldPreloadData';

const BOOTSTRAP_URL = '/api/client-config/';

const bootApplication = (data: Config) => {
  window.csrfCookieName = data.csrfCookieName;
  window.superUserCookieName = data.superUserCookieName;
  window.superUserCookieDomain = data.superUserCookieDomain ?? undefined;

  return data;
};

/**
 * Load the client configuration data using the BOOTSTRAP_URL. Used when
 * running in standalone SPA mode.
 */
async function bootWithHydration() {
  const response = await fetch(BOOTSTRAP_URL);
  const data: Config = await response.json();

  const devUiOrgSlug = getDevUiOrganizationSlug();
  if (devUiOrgSlug) {
    // The last organization in client-config can belong to another region.
    // On an organization subdomain, bootstrap that organization instead.
    data.lastOrganization = devUiOrgSlug;
  }

  // Shim up the initialData payload to quack like it came from
  // a customer-domains initial request. Because our initial call to BOOTSTRAP_URL
  // will not be on a customer domain, the response will not include this context.
  if (data.customerDomain === null && window.__SENTRY_DEV_UI) {
    const domain = extractSlug(window.location.host);
    if (domain) {
      data.customerDomain = {
        organizationUrl: `https://${domain.slug}.sentry.io`,
        sentryUrl: 'https://sentry.io',
        subdomain: domain.slug,
      };
    }
  }
  window.__initialData = data;

  bootApplication(data);
  preloadOrganizationData(data);
  applyPreloadedThemeDark(data);

  return data;
}

/**
 * Django renders `data-theme-dark` on <html>, and in SPA mode the inline script in
 * index.ejs sets it from client config. Backends that predate `themeDark` leave it
 * out, so derive it from the preloaded organization instead, before React mounts.
 */
function applyPreloadedThemeDark(config: Config) {
  const organizationRequest = window.__sentry_preload?.organization;
  if (config.themeDark !== undefined || !organizationRequest) {
    return;
  }
  organizationRequest.then(
    ([organization]: ApiResult<Organization>) => {
      const themeDark = getThemeDark(
        config.user?.options.themeVariantDark,
        organization.features.includes('theme-variants')
      );
      if (themeDark) {
        document.documentElement.dataset.themeDark = themeDark;
      }
    },
    // A failed preload is reported by reportPreloadRequestMetrics.
    () => {}
  );
}

class PreloadRequestError extends Error {
  name = 'PreloadRequestError';

  constructor(
    readonly status: number,
    readonly statusText: string
  ) {
    super(`Preload request failed with status ${status} ${statusText}`);
  }
}

async function promiseRequest(url: string): Promise<ApiResult> {
  // Network and JSON parse failures reject with their original errors
  const response = await fetch(url, {
    method: 'GET',
    headers: {
      Accept: 'application/json; charset=utf-8',
      'Content-Type': 'application/json',
      'sentry-trace': window.__initialData.initialTrace.sentry_trace,
      baggage: window.__initialData.initialTrace.baggage,
    },
    credentials: 'include',
    priority: 'high',
  });
  if (response.status >= 200 && response.status < 300) {
    const text = await response.text();
    const json = JSON.parse(text);
    const responseMeta: ResponseMeta = {
      status: response.status,
      statusText: response.statusText,
      responseJSON: json,
      responseText: text,
      getResponseHeader: (header: string) => response.headers.get(header),
    };
    return [json, response.statusText, responseMeta];
  }
  throw new PreloadRequestError(response.status, response.statusText);
}

function preloadOrganizationData(config: Config) {
  const preloadData = shouldPreloadData(config);

  if (!preloadData) {
    return;
  }
  let slug = config.lastOrganization;
  if (!slug && config.customerDomain) {
    slug = config.customerDomain.subdomain;
  }

  let host = '';
  if (config.links?.regionUrl && config.links?.regionUrl !== config.links?.sentryUrl) {
    host = config.links.regionUrl;
  }
  // When running in 'dev-ui' mode we need to use /region/$region instead of
  // subdomains so that webpack/vercel can proxy requests.
  if (host && window.__SENTRY_DEV_UI) {
    if (getDevUiOrganizationSlug()) {
      // The dev-ui proxy routes organization-domain requests to that organization.
      host = '';
    } else {
      const domainpattern = /https?:\/\/([^.]*)\.sentry.io/;
      const domainmatch = host.match(domainpattern);
      if (domainmatch) {
        host = `/region/${domainmatch[1]}`;
      }
    }
  }

  function makeUrl(suffix: string) {
    return host + '/api/0/organizations/' + slug + suffix;
  }

  const preloadPromises: Record<string, any> = {orgSlug: slug};
  window.__sentry_preload = preloadPromises;

  // The SDK is not initialized yet, so record each request's outcome to be
  // reported as metrics once it is. Handling the rejection here also keeps
  // failed requests from surfacing as unhandled rejections; the bootstrap
  // queries still receive the rejected request promise.
  const preloadResults: NonNullable<typeof window.__sentry_preload_results> = {};
  window.__sentry_preload_results = preloadResults;

  function trackRequest(name: PreloadRequestName, url: string) {
    const startTime = performance.now();
    const promise = promiseRequest(url);
    preloadResults[name] = promise.then(
      ([, , responseMeta]): PreloadRequestResult => ({
        outcome: 'success',
        status: responseMeta?.status,
        durationMs: performance.now() - startTime,
      }),
      (error: Error): PreloadRequestResult => ({
        outcome: 'error',
        status: error instanceof PreloadRequestError ? error.status : undefined,
        error,
        errorName: error.name,
        durationMs: performance.now() - startTime,
      })
    );
    return promise;
  }

  try {
    if (!slug) {
      return;
    }
    preloadPromises.organization = trackRequest(
      'organization',
      makeUrl('/?detailed=0&include_feature_flags=1')
    );
    preloadPromises.projects = trackRequest(
      'projects',
      makeUrl('/projects/?all_projects=1&collapse=latestDeploys&collapse=unusedFeatures')
    );
    preloadPromises.teams = trackRequest('teams', makeUrl('/teams/'));
  } catch (e) {
    // eslint-disable-next-line no-console
    console.error(e);
  }
}

/**
 * Load client configuration bootstrap data. This will detect if the app is
 * running in SPA mode or being booted from the django-rendered layout.html
 * template.
 */
export async function bootstrap() {
  const bootstrapData = window.__initialData;

  // If __initialData is not already set on the window, we are likely running in
  // pure SPA mode, meaning django is not serving our frontend application and we
  // need to make an API request to hydrate the bootstrap data to boot the app.
  if (bootstrapData === undefined) {
    return await bootWithHydration();
  }

  return bootApplication(bootstrapData);
}
