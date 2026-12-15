import type {ReactNode} from 'react';

import {act, renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import {useSetQueryParamsQuery} from 'sentry/views/explore/queryParams/context';
import {SpansQueryParamsProvider} from 'sentry/views/explore/spans/spansQueryParamsProvider';

import {Tab, useTab} from './useTab';

function Wrapper({children}: {children: ReactNode}) {
  return <SpansQueryParamsProvider>{children}</SpansQueryParamsProvider>;
}

function makeInitialRouterConfig({table}: {table: string}) {
  return {
    location: {pathname: '/organizations/org-slug/explore/traces/', query: {table}},
  };
}

describe('useTab', () => {
  it('keeps a query edit and a tab change in one history entry', async () => {
    const {result, router} = renderHookWithProviders(
      () => {
        const [, setTab] = useTab();
        const setQuery = useSetQueryParamsQuery();
        return {setTab, setQuery};
      },
      {
        additionalWrapper: Wrapper,
        initialRouterConfig: {
          location: {
            pathname: '/organizations/org-slug/explore/traces/',
            query: {mode: 'aggregate', query: 'span.op:db', cursor: '0:50:0'},
          },
        },
      }
    );

    act(() => {
      result.current.setQuery('span.op:http');
      result.current.setTab(Tab.TRACE);
    });

    await waitFor(() =>
      expect(router.location.query).toEqual({
        mode: 'samples',
        query: 'span.op:http',
        table: 'trace',
      })
    );
    router.navigate(-1);
    expect(router.location.query).toEqual({
      mode: 'aggregate',
      query: 'span.op:db',
      cursor: '0:50:0',
    });
  });

  it('uses spans as default tab', () => {
    const {result} = renderHookWithProviders(useTab, {additionalWrapper: Wrapper});
    expect(result.current[0]).toEqual(Tab.SPAN);
  });

  it('uses span tab', () => {
    const {result} = renderHookWithProviders(useTab, {additionalWrapper: Wrapper});
    expect(result.current[0]).toEqual(Tab.SPAN);
  });

  it('uses trace tab', () => {
    const {result} = renderHookWithProviders(useTab, {
      additionalWrapper: Wrapper,
      initialRouterConfig: makeInitialRouterConfig({table: 'trace'}),
    });
    expect(result.current[0]).toEqual(Tab.TRACE);
  });

  it('sets span tab', () => {
    const {result} = renderHookWithProviders(useTab, {
      additionalWrapper: Wrapper,
      initialRouterConfig: makeInitialRouterConfig({table: 'trace'}),
    });
    expect(result.current[0]).toEqual(Tab.TRACE);
    act(() => result.current[1](Tab.SPAN));
    expect(result.current[0]).toEqual(Tab.SPAN);
  });

  it('sets trace tab', () => {
    const {result} = renderHookWithProviders(useTab, {additionalWrapper: Wrapper});
    expect(result.current[0]).toEqual(Tab.SPAN);
    act(() => result.current[1](Tab.TRACE));
    expect(result.current[0]).toEqual(Tab.TRACE);
  });
});
