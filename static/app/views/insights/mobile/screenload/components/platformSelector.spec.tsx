import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {localStorageWrapper} from 'sentry/utils/localStorage';
import {PLATFORM_LOCAL_STORAGE_KEY} from 'sentry/views/insights/mobile/common/queries/useCrossPlatformProject';

import {PlatformSelector} from './platformSelector';

describe('PlatformSelector', () => {
  beforeEach(() => {
    localStorageWrapper.clear();
  });

  it('selects the platform from the URL over the stored one', () => {
    localStorageWrapper.setItem(PLATFORM_LOCAL_STORAGE_KEY, 'Android');

    render(<PlatformSelector />, {
      initialRouterConfig: {location: {pathname: '/mobile/', query: {platform: 'iOS'}}},
    });

    expect(screen.getByRole('radio', {name: 'iOS'})).toBeChecked();
  });

  it('pushes the selected platform to the URL and resets the cursor', async () => {
    const {router} = render(<PlatformSelector />, {
      initialRouterConfig: {
        location: {
          pathname: '/mobile/',
          query: {project: '1', platform: 'Android', screensCursor: '0:50:0'},
        },
      },
    });

    await userEvent.click(screen.getByRole('radio', {name: 'iOS'}));

    await waitFor(() =>
      expect(router.location.query).toEqual({project: '1', platform: 'iOS'})
    );
    expect(screen.getByRole('radio', {name: 'iOS'})).toBeChecked();
    expect(localStorageWrapper.getItem(PLATFORM_LOCAL_STORAGE_KEY)).toBe('iOS');

    router.navigate(-1);

    await waitFor(() =>
      expect(screen.getByRole('radio', {name: 'Android'})).toBeChecked()
    );
  });
});
