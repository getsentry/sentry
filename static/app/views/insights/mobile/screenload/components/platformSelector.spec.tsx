import {act, render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {PlatformSelector} from './platformSelector';

describe('PlatformSelector', () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it('selects the platform from the URL', () => {
    render(<PlatformSelector />, {
      initialRouterConfig: {location: {pathname: '/mobile/', query: {platform: 'iOS'}}},
    });

    expect(screen.getByRole('radio', {name: 'iOS'})).toBeChecked();
  });

  it('changes the platform, resets the cursor, and keeps the other params', async () => {
    const {router} = render(<PlatformSelector />, {
      initialRouterConfig: {
        location: {
          pathname: '/mobile/',
          query: {platform: 'Android', project: '1', screensCursor: '0:50:0'},
        },
      },
    });

    await userEvent.click(screen.getByRole('radio', {name: 'iOS'}));

    await waitFor(() =>
      expect(router.location.query).toEqual({platform: 'iOS', project: '1'})
    );
    expect(screen.getByRole('radio', {name: 'iOS'})).toBeChecked();

    act(() => router.navigate(-1));

    await waitFor(() =>
      expect(screen.getByRole('radio', {name: 'Android'})).toBeChecked()
    );
  });
});
