import {useEffect} from 'react';

type OverlayHost = 'GlobalDrawer' | 'GlobalModal' | 'ToastProvider';
type StoreHost = Exclude<OverlayHost, 'GlobalDrawer'>;

const mountedHosts: Record<StoreHost, number> = {GlobalModal: 0, ToastProvider: 0};
const warnedApis = new Set<string>();

function shouldWarn(api: string) {
  return (
    process.env.NODE_ENV !== 'production' &&
    process.env.NODE_ENV !== 'test' &&
    !warnedApis.has(api)
  );
}

/**
 * Warns once per API that it needs `host`, which `ScrapsProvider` mounts.
 */
export function warnMissingOverlayHost(host: OverlayHost, api: string) {
  if (!shouldWarn(api)) {
    return;
  }
  warnedApis.add(api);
  // eslint-disable-next-line no-console
  console.warn(
    `[@sentry/scraps] ${api} did nothing because no <${host}> is mounted. ` +
      `Wrap your app in <ScrapsProvider> from '@sentry/scraps/provider'.`
  );
}

/**
 * Counts mounted instances of a store-backed host so its API can tell when
 * nothing will render a request.
 */
export function useRegisterOverlayHost(host: StoreHost) {
  useEffect(() => {
    mountedHosts[host]++;
    return () => {
      mountedHosts[host]--;
    };
  }, [host]);
}

/**
 * Store-backed APIs can run before their host mounts, for example in a child's
 * mount effect, so check again after the current render settles.
 */
export function checkOverlayHostMounted(host: StoreHost, api: string) {
  if (mountedHosts[host] > 0 || !shouldWarn(api)) {
    return;
  }
  setTimeout(() => {
    if (mountedHosts[host] === 0) {
      warnMissingOverlayHost(host, api);
    }
  }, 0);
}
