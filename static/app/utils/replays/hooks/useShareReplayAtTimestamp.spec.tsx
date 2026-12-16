import {act, renderHookWithProviders, screen} from 'sentry-test/reactTestingLibrary';
import {renderGlobalModal} from 'sentry-test/renderGlobalModal';
import {setWindowLocation} from 'sentry-test/utils';

import {useShareReplayAtTimestamp} from './useShareReplayAtTimestamp';

afterEach(() => setWindowLocation('http://localhost/'));

it('keeps the playlist referrer and repeated filters in a shared replay', async () => {
  setWindowLocation(
    'http://localhost/replays/id/?referrer=issueReplays&project=1&project=2&f_n_method=GET&f_n_method=POST&playlistStart=2026-01-01&playlistEnd=2026-01-02&t=12'
  );
  renderGlobalModal();
  const {result} = renderHookWithProviders(useShareReplayAtTimestamp);
  act(() => result.current());

  const input = await screen.findByRole<HTMLInputElement>('textbox', {
    name: 'Deeplink to current timestamp',
  });
  const {searchParams} = new URL(input.value);
  expect(searchParams.get('referrer')).toBe('issueReplays');
  expect(searchParams.getAll('project')).toEqual(['1', '2']);
  expect(searchParams.getAll('f_n_method')).toEqual(['GET', 'POST']);
  expect(searchParams.get('playlistStart')).toBe('2026-01-01');
  expect(searchParams.get('playlistEnd')).toBe('2026-01-02');
  expect(searchParams.getAll('t')).toEqual(['0']);
});
