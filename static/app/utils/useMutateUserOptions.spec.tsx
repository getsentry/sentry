import {useMutation} from '@tanstack/react-query';
import {UserFixture} from 'sentry-fixture/user';

import {act, renderHookWithProviders} from 'sentry-test/reactTestingLibrary';

import {ConfigStore} from 'sentry/stores/configStore';

import {useUserOptionsMutationOptions} from './useMutateUserOptions';

describe('useUserOptionsMutationOptions', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
    ConfigStore.set(
      'user',
      UserFixture({
        options: {
          ...UserFixture().options,
          clock24Hours: false,
          themeVariantDark: 'default',
        },
      })
    );
  });

  it('rolls back only the options of a failed save', async () => {
    MockApiClient.addMockResponse({
      url: '/users/me/',
      method: 'PUT',
      statusCode: 500,
      body: {},
      match: [MockApiClient.matchData({options: {themeVariantDark: 'ash'}})],
    });
    MockApiClient.addMockResponse({
      url: '/users/me/',
      method: 'PUT',
      body: UserFixture(),
      match: [MockApiClient.matchData({options: {clock24Hours: true}})],
    });

    const {result} = renderHookWithProviders(() =>
      useMutation(useUserOptionsMutationOptions())
    );

    await act(() =>
      Promise.allSettled([
        result.current.mutateAsync({themeVariantDark: 'ash'}),
        result.current.mutateAsync({clock24Hours: true}),
      ])
    );

    const options = ConfigStore.get('user').options;
    expect(options.themeVariantDark).toBe('default');
    expect(options.clock24Hours).toBe(true);
  });
});
