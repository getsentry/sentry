import {RequestError} from 'sentry/utils/requestError/requestError';

const PERFETTO_ORIGIN = 'https://ui.perfetto.dev';
const POLL_INTERVAL_MS = 100;
const READY_TIMEOUT_MS = 30_000;

interface OpenInPerfettoOptions {
  fileName: string;
  url: string;
}

type OpenInPerfettoResult = 'opened' | 'blocked' | 'closed';

/**
 * Opens a trace in the Perfetto UI. The trace needs the user's session, so we
 * download it here and hand it over with `postMessage`.
 *
 * Call this directly from a click handler, otherwise browsers block the tab.
 *
 * https://perfetto.dev/docs/visualization/deep-linking-to-perfetto-ui
 */
export async function openInPerfetto({
  fileName,
  url,
}: OpenInPerfettoOptions): Promise<OpenInPerfettoResult> {
  // `noopener` would drop the window handle that `postMessage` needs.
  const perfettoWindow = window.open(PERFETTO_ORIGIN, '_blank');
  if (!perfettoWindow) {
    return 'blocked';
  }

  const controller = new AbortController();
  let isReady = false;
  let pollInterval: number | undefined;
  let readyTimeout: number | undefined;

  const ping = () => perfettoWindow.postMessage('PING', PERFETTO_ORIGIN);

  const ready = new Promise<void>((resolve, reject) => {
    readyTimeout = window.setTimeout(
      () => reject(new Error('Perfetto did not respond')),
      READY_TIMEOUT_MS
    );
    window.addEventListener(
      'message',
      event => {
        if (
          event.source === perfettoWindow &&
          event.origin === PERFETTO_ORIGIN &&
          event.data === 'PONG'
        ) {
          isReady = true;
          window.clearTimeout(readyTimeout);
          resolve();
        }
      },
      {signal: controller.signal}
    );
  });

  const closed = new Promise<null>(resolve => {
    pollInterval = window.setInterval(() => {
      if (perfettoWindow.closed) {
        resolve(null);
      } else if (!isReady) {
        ping();
      }
    }, POLL_INTERVAL_MS);
  });

  ping();

  try {
    const result = await Promise.race([
      closed,
      Promise.all([downloadTrace(url, controller.signal), ready]),
    ]);
    if (!result) {
      return 'closed';
    }

    const [buffer] = result;
    perfettoWindow.postMessage(
      // Perfetto uploads shared traces to public storage, so sharing stays off.
      {
        perfetto: {
          buffer,
          title: fileName,
          fileName,
          downloadable: true,
          shareable: false,
        },
      },
      PERFETTO_ORIGIN,
      [buffer]
    );
    return 'opened';
  } catch (error) {
    if (perfettoWindow.closed) {
      return 'closed';
    }
    perfettoWindow.close();
    throw error;
  } finally {
    window.clearInterval(pollInterval);
    window.clearTimeout(readyTimeout);
    controller.abort();
  }
}

async function downloadTrace(url: string, signal: AbortSignal): Promise<ArrayBuffer> {
  const response = await fetch(url, {
    credentials: 'include',
    headers: {Accept: '*/*'},
    signal,
  });

  if (!response.ok) {
    throw new RequestError('GET', url, new Error('Failed to download trace'), {
      getResponseHeader: header => response.headers.get(header),
      responseJSON: undefined,
      responseText: '',
      status: response.status,
      statusText: response.statusText,
    });
  }

  const buffer = await response.arrayBuffer();
  if (buffer.byteLength === 0) {
    throw new Error('Trace is empty');
  }
  return buffer;
}
