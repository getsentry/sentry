import {useEffect, useRef, useSyncExternalStore} from 'react';
import type {connect, disconnect, getInstanceByDom, graphic} from 'echarts/core';

/**
 * The parts of `echarts/core` that code outside of the chart renderer calls.
 * Importing them from here instead of from `echarts/core` keeps echarts out of
 * every chunk except the lazily loaded chart renderer.
 */
interface EChartsRuntime {
  connect: typeof connect;
  disconnect: typeof disconnect;
  getInstanceByDom: typeof getInstanceByDom;
  graphic: typeof graphic;
}

type EChartsCoreModule = typeof import('./echartsCore');

let coreModule: EChartsCoreModule | undefined;
let corePromise: Promise<EChartsCoreModule> | undefined;
let hasExtras = false;
let extrasPromise: Promise<void> | undefined;
const loadListeners = new Set<() => void>();
const chartAttachListeners = new Set<() => void>();

function notifyLoaded() {
  for (const listener of loadListeners) {
    listener();
  }
}

function subscribeToLoad(listener: () => void) {
  loadListeners.add(listener);
  return () => {
    loadListeners.delete(listener);
  };
}

const MAX_IMPORT_RETRIES = 2;

/**
 * A chunk that failed to download is requested again by the next `import()`.
 * Without a retry, one dropped request leaves every chart on the page empty.
 */
async function importWithRetry<T>(load: () => Promise<T>): Promise<T> {
  for (let attempt = 0; ; attempt++) {
    try {
      return await load();
    } catch (error) {
      if (attempt === MAX_IMPORT_RETRIES) {
        throw error;
      }
    }
  }
}

/**
 * Loads the chart renderer: echarts with the chart types and components that
 * most charts use.
 */
export function loadEchartsCore() {
  corePromise ??= importWithRetry(() => import('./echartsCore')).then(
    module => {
      coreModule = module;
      notifyLoaded();
      return module;
    },
    error => {
      // Let the next chart try again
      corePromise = undefined;
      throw error;
    }
  );
  return corePromise;
}

/**
 * Loads the chart types, components and the canvas renderer that only some
 * charts use.
 */
export function loadEchartsExtras() {
  extrasPromise ??= importWithRetry(() => import('./echartsExtras')).then(
    () => {
      hasExtras = true;
      notifyLoaded();
    },
    error => {
      extrasPromise = undefined;
      throw error;
    }
  );
  return extrasPromise;
}

/**
 * The chart renderer component and the option to give it, or `null` while
 * the renderer (or the extras the chart needs) is still loading. This is not
 * `React.lazy` so that a chart renders synchronously whenever the renderer is
 * already there.
 *
 * A chart that is already showing can start to need the extras, for example
 * when scatter samples arrive after the lines. It keeps the option it last
 * rendered until they have loaded, instead of unmounting and losing its
 * echarts instance.
 */
export function useEchartsCore<Option>(option: Option, needsExtras: boolean) {
  const core = useSyncExternalStore(subscribeToLoad, () => coreModule);
  const extrasReady = useSyncExternalStore(subscribeToLoad, () => hasExtras);
  const canRenderOption = core !== undefined && (extrasReady || !needsExtras);

  useEffect(() => {
    void loadEchartsCore();
    if (needsExtras) {
      void loadEchartsExtras();
    }
  }, [needsExtras]);

  const renderedOptionRef = useRef<{option: Option} | null>(null);
  useEffect(() => {
    if (canRenderOption) {
      renderedOptionRef.current = {option};
    }
  }, [canRenderOption, option]);

  if (!core) {
    return null;
  }

  if (canRenderOption) {
    return {EChartsCore: core.EChartsCore, option};
  }

  // Deliberately read during render, like `usePrevious`: the extras finishing
  // their load re-renders the chart through the store above.
  // oxlint-disable-next-line react/refs
  const rendered = renderedOptionRef.current;
  // oxlint-disable-next-line react/refs
  return rendered && {EChartsCore: core.EChartsCore, option: rendered.option};
}

/**
 * echarts, if the chart renderer has loaded. Chart instances and chart event
 * handlers only exist after it has, so `undefined` means there is nothing to
 * connect or look up yet.
 */
export function getLoadedEcharts(): EChartsRuntime | undefined {
  return coreModule?.echartsRuntime;
}

/**
 * Loads the chart renderer and resolves with echarts. Use this for calls that
 * may run before any chart has rendered, like connecting a chart group.
 */
export async function loadEcharts(): Promise<EChartsRuntime> {
  const {echartsRuntime} = await loadEchartsCore();
  return echartsRuntime;
}

export function notifyChartAttached() {
  for (const listener of chartAttachListeners) {
    listener();
  }
}

/**
 * Chart refs stay empty until the chart renderer has loaded. Subscribe to be
 * told when any chart attaches its ref, then check your own ref.
 */
export function onChartAttached(listener: () => void) {
  chartAttachListeners.add(listener);
  return () => {
    chartAttachListeners.delete(listener);
  };
}

/**
 * The chart a ref points to, re-rendering once it attaches. Use this instead
 * of reading `chartRef.current` in an effect that only runs on mount, which
 * finds the ref empty when the chart renderer was still loading.
 */
export function useAttachedChart<Chart>(chartRef: React.RefObject<Chart | null>) {
  return useSyncExternalStore(onChartAttached, () => chartRef.current);
}
