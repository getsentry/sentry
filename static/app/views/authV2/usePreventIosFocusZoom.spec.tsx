import {renderHook} from 'sentry-test/reactTestingLibrary';

import {usePreventIosFocusZoom} from './usePreventIosFocusZoom';

const VIEWPORT = 'width=device-width, initial-scale=1';
const IPHONE_UA =
  'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1';
const ANDROID_UA =
  'Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36';

describe('usePreventIosFocusZoom', () => {
  let viewport: HTMLMetaElement;

  beforeEach(() => {
    viewport = document.createElement('meta');
    viewport.name = 'viewport';
    viewport.content = VIEWPORT;
    document.head.appendChild(viewport);
  });

  afterEach(() => {
    viewport.remove();
    jest.restoreAllMocks();
  });

  it('limits the viewport scale on iOS and restores it on unmount', () => {
    jest.spyOn(navigator, 'userAgent', 'get').mockReturnValue(IPHONE_UA);

    const {unmount} = renderHook(usePreventIosFocusZoom);
    expect(viewport.content).toBe(`${VIEWPORT}, maximum-scale=1`);

    unmount();
    expect(viewport.content).toBe(VIEWPORT);
  });

  it('leaves the viewport alone on other browsers', () => {
    jest.spyOn(navigator, 'userAgent', 'get').mockReturnValue(ANDROID_UA);

    renderHook(usePreventIosFocusZoom);
    expect(viewport.content).toBe(VIEWPORT);
  });
});
