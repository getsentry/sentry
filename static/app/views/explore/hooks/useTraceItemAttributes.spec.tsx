import {QueryClientProvider} from '@tanstack/react-query';

import {makeTestQueryClient} from 'sentry-test/queryClient';
import {act, renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import {useLogItemAttributes} from './useTraceItemAttributes';

describe('useTraceItemAttributes', () => {
  afterEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('retains attributes while fetching a new search in the same scope', async () => {
    const queryClient = makeTestQueryClient();
    const url = '/organizations/org-slug/trace-items/attributes/';
    MockApiClient.addMockResponse({
      url,
      body: [
        {
          key: 'custom.unique',
          name: 'custom.unique',
          attributeType: 'string',
          attributeSource: {source_type: 'user'},
        },
      ],
    });
    const searchRequest = Promise.withResolvers<void>();
    MockApiClient.addMockResponse({
      url,
      body: [],
      match: [MockApiClient.matchQuery({substringMatch: 'other'})],
      asyncDelay: searchRequest.promise,
    });

    const {result, rerender} = renderHookWithProviders(
      ({search}) => useLogItemAttributes({search, projects: [1]}),
      {
        initialProps: {search: ''},
        additionalWrapper: ({children}) => (
          <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
        ),
      }
    );
    await waitFor(() => expect(result.current.attributes['custom.unique']).toBeDefined());

    rerender({search: 'other'});
    expect(result.current.isLoading).toBe(true);
    expect(result.current.attributes['custom.unique']).toBeDefined();

    act(() => searchRequest.resolve());
    await waitFor(() =>
      expect(result.current.attributes['custom.unique']).toBeUndefined()
    );
  });

  it('updates hidden fields and aliases without a new response', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/trace-items/attributes/',
      body: [
        {
          key: 'custom.key',
          name: 'custom.key',
          attributeType: 'string',
          attributeSource: {source_type: 'sentry'},
          secondaryAliases: ['other.key'],
        },
      ],
    });

    const {result, rerender} = renderHookWithProviders(
      ({hidden}) => useLogItemAttributes({projects: [1]}, 'string', hidden),
      {initialProps: {hidden: ['custom.key']}}
    );
    await waitFor(() =>
      expect(result.current.secondaryAliases['other.key']).toBeDefined()
    );
    expect(result.current.attributes['custom.key']).toBeUndefined();

    rerender({hidden: ['other.key']});
    expect(result.current.attributes['custom.key']).toBeDefined();
    expect(result.current.secondaryAliases['other.key']).toBeUndefined();
  });

  it('marks the default attributes as sent by Sentry', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/trace-items/attributes/',
      body: [],
    });

    const {result} = renderHookWithProviders(() =>
      useLogItemAttributes({projects: [1]}, 'number')
    );
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    expect(result.current.attributes.severity_number?.attributeSource).toBe('sentry');
  });
});
