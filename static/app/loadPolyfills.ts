// Shared by every entry point that renders the app (static/app/index.tsx and
// static/gsAdmin/index.tsx). Await both before rendering anything.

// The build does not inject core-js. Built-ins the app uses that some supported
// browsers lack live in sentry/polyfills, fetched only by those browsers. Keep
// this detection in sync with the modules listed there.
export function loadPolyfills(): Promise<unknown> | undefined {
  const hasBuiltIns =
    'withResolvers' in Promise && // Safari 17.4
    'groupBy' in Object && // Safari 17.4
    'groupBy' in Map && // Safari 17.4
    'parse' in URL && // Safari 18
    'escape' in RegExp && // Safari 18.2
    'rawJSON' in JSON && // Safari 18.4
    'Iterator' in globalThis; // Safari 18.4
  return hasBuiltIns ? undefined : import('sentry/polyfills');
}

// Date formatting uses native Temporal where it exists. Everywhere else the
// polyfill has to be installed before anything renders: without it every date
// renders as "Invalid date".
export function loadTemporal(): Promise<unknown> | undefined {
  return 'Temporal' in globalThis
    ? undefined
    : import('@sentry/scraps/dateTime/temporalPolyfill').then(
        ({installTemporalPolyfill}) => installTemporalPolyfill()
      );
}
