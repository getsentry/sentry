import {isHeadlessBrowser, isServiceWorkerSupported} from './isServiceWorkerSupported';

const CHROME_UA =
  'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36';
const HEADLESS_CHROME_UA =
  'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) HeadlessChrome/149.0.7827.0 Safari/537.36';

function mockNavigator({
  userAgent = CHROME_UA,
  webdriver = false,
}: {
  userAgent?: string;
  webdriver?: boolean;
}) {
  jest.spyOn(navigator, 'userAgent', 'get').mockReturnValue(userAgent);
  Object.defineProperty(navigator, 'webdriver', {
    configurable: true,
    get: () => webdriver,
  });
  Object.defineProperty(navigator, 'serviceWorker', {
    configurable: true,
    get: () => ({}),
  });
}

describe('isServiceWorkerSupported', () => {
  afterEach(() => {
    jest.restoreAllMocks();
    // @ts-expect-error: remove the instance overrides so the prototype values return
    delete navigator.webdriver;
    // @ts-expect-error: jsdom has no serviceWorker on its prototype
    delete navigator.serviceWorker;
  });

  it('is supported in a regular browser', () => {
    mockNavigator({});

    expect(isHeadlessBrowser()).toBe(false);
    expect(isServiceWorkerSupported()).toBe(true);
  });

  it('is not supported in HeadlessChrome', () => {
    mockNavigator({userAgent: HEADLESS_CHROME_UA});

    expect(isHeadlessBrowser()).toBe(true);
    expect(isServiceWorkerSupported()).toBe(false);
  });

  it('is not supported when the browser is driven by webdriver', () => {
    mockNavigator({webdriver: true});

    expect(isHeadlessBrowser()).toBe(true);
    expect(isServiceWorkerSupported()).toBe(false);
  });

  it('is not supported when the serviceWorker API is missing', () => {
    mockNavigator({});
    // @ts-expect-error: simulate a browser without the API
    delete navigator.serviceWorker;

    expect(isServiceWorkerSupported()).toBe(false);
  });
});
