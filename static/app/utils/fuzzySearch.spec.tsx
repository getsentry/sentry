import {renderHook, waitFor} from 'sentry-test/reactTestingLibrary';

import {useFuzzySearch} from './fuzzySearch';

describe('useFuzzySearch', () => {
  it('only searches the current items across disabled and active states', async () => {
    const options = {keys: ['name']};
    const {result, rerender} = renderHook((items: Array<{name: string}> | null = null) =>
      useFuzzySearch(items, options)
    );

    expect(result.current).toBeNull();

    rerender([{name: 'browser'}]);
    await waitFor(() => expect(result.current?.search('browser')).toHaveLength(1));

    rerender([{name: 'device'}]);
    expect(result.current?.search('browser')).toHaveLength(0);
    expect(result.current?.search('device')).toHaveLength(1);

    rerender(null);
    expect(result.current).toBeNull();

    rerender([{name: 'release'}]);
    expect(result.current?.search('release')).toHaveLength(1);
  });
});
