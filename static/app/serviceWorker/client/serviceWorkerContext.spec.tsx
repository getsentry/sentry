import * as Sentry from '@sentry/react';

import {render, screen, waitFor} from 'sentry-test/reactTestingLibrary';

import {ServiceWorkerProvider} from './serviceWorkerContext';

const CHROME_UA =
  'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36';
const HEADLESS_CHROME_UA =
  'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) HeadlessChrome/149.0.7827.0 Safari/537.36';

describe('ServiceWorkerProvider', () => {
  const register = jest.fn();

  beforeAll(() => {
    Object.defineProperty(navigator, 'serviceWorker', {
      configurable: true,
      value: {register, addEventListener: jest.fn(), removeEventListener: jest.fn()},
    });
  });

  beforeEach(() => {
    register.mockReset().mockResolvedValue(undefined);
  });

  afterEach(() => {
    jest.restoreAllMocks();
  });

  afterAll(() => {
    // @ts-expect-error: jsdom has no serviceWorker on its prototype
    delete navigator.serviceWorker;
  });

  it('registers the worker in a regular browser', async () => {
    jest.spyOn(navigator, 'userAgent', 'get').mockReturnValue(CHROME_UA);

    render(
      <ServiceWorkerProvider>
        <div>app</div>
      </ServiceWorkerProvider>
    );

    await waitFor(() => expect(register).toHaveBeenCalledTimes(1));
  });

  it('skips registration in a headless browser', async () => {
    jest.spyOn(navigator, 'userAgent', 'get').mockReturnValue(HEADLESS_CHROME_UA);

    render(
      <ServiceWorkerProvider>
        <div>app</div>
      </ServiceWorkerProvider>
    );

    expect(await screen.findByText('app')).toBeInTheDocument();
    expect(register).not.toHaveBeenCalled();
  });

  it('does not report registration blocked by browser settings', async () => {
    jest.spyOn(navigator, 'userAgent', 'get').mockReturnValue(CHROME_UA);
    const captureException = jest.spyOn(Sentry, 'captureException');
    const blocked = new DOMException(
      'The user denied permission to use Service Worker.',
      'NotSupportedError'
    );
    register.mockRejectedValue(blocked);

    render(
      <ServiceWorkerProvider>
        <div>app</div>
      </ServiceWorkerProvider>
    );

    await waitFor(() => expect(register).toHaveBeenCalledTimes(1));
    await expect(register.mock.results.at(-1)?.value).rejects.toBe(blocked);
    expect(captureException).not.toHaveBeenCalled();
  });

  it('reports unexpected registration errors', async () => {
    jest.spyOn(navigator, 'userAgent', 'get').mockReturnValue(CHROME_UA);
    const captureException = jest.spyOn(Sentry, 'captureException');
    const error = new DOMException(
      'The script does not have a MIME type.',
      'SecurityError'
    );
    register.mockRejectedValue(error);

    render(
      <ServiceWorkerProvider>
        <div>app</div>
      </ServiceWorkerProvider>
    );

    await waitFor(() => expect(captureException).toHaveBeenCalledWith(error));
  });
});
