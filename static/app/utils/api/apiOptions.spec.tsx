import {skipToken, useMutation, useQuery} from '@tanstack/react-query';
import {expectTypeOf} from 'expect-type';

import {renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import type {ApiContracts} from './apiContracts';
import type {ApiResponse} from './apiFetch';
import {apiOptions, selectJsonWithHeaders} from './apiOptions';
import {parseQueryKey} from './apiQueryKey';
import type {KnownGetsentryApiUrls} from './knownGetsentryApiUrls';
import type {KnownSentryApiUrls} from './knownSentryApiUrls.generated';

type Promisable<T> = T | Promise<T>;
type QueryFunctionResult<T> = Promisable<ApiResponse<T>>;

describe('apiOptions', () => {
  it('infers the response type from the published API contract', () => {
    const options = apiOptions.query('/organizations/$organizationIdOrSlug/teams/', {
      staleTime: 0,
      path: {organizationIdOrSlug: 'org-slug'},
    });

    type Expected =
      ApiContracts['/organizations/$organizationIdOrSlug/teams/']['GET']['responses'][200];
    expectTypeOf(options.queryFn).returns.toEqualTypeOf<QueryFunctionResult<Expected>>();
  });

  it('rejects routes without a published GET', () => {
    // @ts-expect-error `/api-tokens/` isn't in the published spec
    apiOptions.query('/api-tokens/', {staleTime: 0});
  });

  it('maps every published route onto a known frontend route', () => {
    // A published path whose params don't camelCase to the frontend's names
    // would leave its contract unusable.
    expectTypeOf<
      Exclude<keyof ApiContracts, KnownSentryApiUrls | KnownGetsentryApiUrls>
    >().toEqualTypeOf<never>();
  });

  it('should encode path parameters correctly', () => {
    const options = apiOptions.as<unknown>()(
      '/organizations/$organizationIdOrSlug/releases/$version/',
      {staleTime: 0, path: {organizationIdOrSlug: 'my-org', version: 'v 1.0.0'}}
    );

    const {url, options: keyOptions} = parseQueryKey(options.queryKey);
    expect(url).toBe('/organizations/my-org/releases/v%201.0.0/');
    expect(keyOptions.path).toEqual({organizationIdOrSlug: 'my-org', version: 'v 1.0.0'});
  });

  it('keeps the url template parts and path params in the key', () => {
    const options = apiOptions.as<unknown>()('/api-tokens/$tokenId/', {
      staleTime: 0,
      path: {tokenId: '123'},
    });

    expect(options.queryKey).toEqual([
      '_api',
      {
        url: '/api-tokens/123/',
        urlParts: ['api-tokens', '$tokenId'],
        options: {path: {tokenId: '123'}},
      },
    ]);
  });

  it('strips undefined top-level values from options in queryKey', () => {
    const options = apiOptions.as<unknown>()('/api-tokens/$tokenId/', {
      staleTime: 0,
      path: {tokenId: '123'},
      query: undefined,
      method: undefined,
    });

    expect(options.queryKey).toEqual([
      '_api',
      {
        url: '/api-tokens/123/',
        urlParts: ['api-tokens', '$tokenId'],
        options: {path: {tokenId: '123'}},
      },
    ]);
  });

  it('strips undefined deep values from options in queryKey', () => {
    const options = apiOptions.as<unknown>()('/api-tokens/$tokenId/', {
      staleTime: 0,
      path: {tokenId: '123'},
      query: {foo: undefined, bar: undefined},
      method: undefined,
    });

    expect(options.queryKey).toEqual([
      '_api',
      {
        url: '/api-tokens/123/',
        urlParts: ['api-tokens', '$tokenId'],
        options: {path: {tokenId: '123'}},
      },
    ]);
  });

  it('keeps defined values when stripping undefined ones', () => {
    const options = apiOptions.as<unknown>()('/api-tokens/$tokenId/', {
      staleTime: 0,
      path: {tokenId: '123'},
      query: {cursor: 'abc'},
      method: undefined,
    });

    expect(options.queryKey).toEqual([
      '_api',
      {
        url: '/api-tokens/123/',
        urlParts: ['api-tokens', '$tokenId'],
        options: {path: {tokenId: '123'}, query: {cursor: 'abc'}},
      },
    ]);
  });

  it('should not do accidental replacements', () => {
    // @ts-expect-error Using a sample path, not a real one
    const options = apiOptions.as<unknown>()('/projects/$id1/$id', {
      staleTime: 0,
      path: {id: '123', id1: '456'},
    });

    expect(parseQueryKey(options.queryKey).url).toBe('/projects/456/123');
  });

  it('should allow skipToken as path', () => {
    function getOptions(tokenId: string | null) {
      return apiOptions.as<unknown>()('/api-tokens/$tokenId/', {
        staleTime: 0,
        path: tokenId ? {tokenId} : skipToken,
      });
    }

    expect(getOptions('123').queryFn).toEqual(expect.any(Function));
    expect(getOptions('123').queryKey).toEqual([
      '_api',
      {
        url: '/api-tokens/123/',
        urlParts: ['api-tokens', '$tokenId'],
        options: {path: {tokenId: '123'}},
      },
    ]);
    expect(getOptions(null).queryFn).toEqual(skipToken);
    expect(getOptions(null).queryKey).toEqual([
      '_api',
      {url: '/api-tokens/$tokenId/', urlParts: ['api-tokens', '$tokenId'], options: {}},
    ]);
  });

  it('should extract content data per default', async () => {
    const options = apiOptions.as<string[]>()('/projects/', {staleTime: 0});

    MockApiClient.addMockResponse({url: '/projects/', body: ['Project 1', 'Project 2']});

    const {result} = renderHookWithProviders(() => useQuery(options));
    await waitFor(() => expect(result.current.isPending).toBe(false));

    expect(result.current.data).toEqual(['Project 1', 'Project 2']);
  });

  it('should extract headers', async () => {
    const options = apiOptions.as<string[]>()('/projects/', {staleTime: 0});

    MockApiClient.addMockResponse({
      url: '/projects/',
      body: ['Project 1', 'Project 2'],
      headers: {Link: 'my-link', 'X-Hits': '14'},
    });

    const {result} = renderHookWithProviders(() =>
      useQuery({...options, select: selectJsonWithHeaders})
    );

    await waitFor(() => expect(result.current.isPending).toBe(false));

    expect(result.current.data).toEqual({
      json: ['Project 1', 'Project 2'],
      headers: {Link: 'my-link', 'X-Hits': 14, 'X-Max-Hits': undefined},
      status: 200,
    });

    expectTypeOf(result.current.data!.headers).toEqualTypeOf<{
      Link?: string;
      'X-Hits'?: number;
      'X-Max-Hits'?: number;
      'X-Sentry-Direct-Hit'?: string;
    }>();
  });

  it('should extract a non-200 success status', async () => {
    const options = apiOptions.as<string[]>()('/projects/', {staleTime: 0});

    MockApiClient.addMockResponse({
      url: '/projects/',
      body: ['Project 1'],
      statusCode: 201,
    });

    const {result} = renderHookWithProviders(() =>
      useQuery({...options, select: selectJsonWithHeaders})
    );

    await waitFor(() => expect(result.current.isPending).toBe(false));

    expect(result.current.data!.status).toBe(201);
  });

  describe('mutation', () => {
    const teamsUrl = '/organizations/$organizationIdOrSlug/teams/';
    const projectUrl = '/projects/$organizationIdOrSlug/$projectIdOrSlug/';

    it('sends the variables as the body when the options have the path', async () => {
      const request = MockApiClient.addMockResponse({
        url: '/organizations/my-org/teams/',
        method: 'POST',
        body: {id: '1'},
      });
      const {result} = renderHookWithProviders(() =>
        useMutation(
          apiOptions.mutation(teamsUrl, {
            method: 'POST',
            path: {organizationIdOrSlug: 'my-org'},
            query: {referrer: 'test'},
          })
        )
      );

      const response = await result.current.mutateAsync({slug: 'my-team'});

      expect(response).toEqual({id: '1'});
      expect(request).toHaveBeenCalledWith(
        '/organizations/my-org/teams/',
        expect.objectContaining({data: {slug: 'my-team'}, query: {referrer: 'test'}})
      );
    });

    it('takes the path and the body from the variables when the options have no path', async () => {
      const request = MockApiClient.addMockResponse({
        url: '/projects/my-org/my%20project/',
        method: 'PUT',
        body: {},
      });
      const {result} = renderHookWithProviders(() =>
        useMutation(apiOptions.mutation(projectUrl, {method: 'PUT'}))
      );

      await result.current.mutateAsync({
        path: {organizationIdOrSlug: 'my-org', projectIdOrSlug: 'my project'},
        data: {isBookmarked: true},
      });

      expect(request).toHaveBeenCalledWith(
        '/projects/my-org/my%20project/',
        expect.objectContaining({data: {isBookmarked: true}})
      );
    });

    it('sends the variables as the body when the route has no path params', async () => {
      const request = MockApiClient.addMockResponse({
        url: '/api-tokens/',
        method: 'POST',
        body: {},
      });
      const {result} = renderHookWithProviders(() =>
        useMutation(
          apiOptions.asMutation<unknown, {name: string}>()('/api-tokens/', {
            method: 'POST',
          })
        )
      );

      await result.current.mutateAsync({name: 'token'});

      expect(request).toHaveBeenCalledWith(
        '/api-tokens/',
        expect.objectContaining({data: {name: 'token'}})
      );
    });

    it('types the variables and response from the contract', () => {
      const update = apiOptions.mutation(projectUrl, {
        method: 'PUT',
        path: {organizationIdOrSlug: 'my-org', projectIdOrSlug: 'my-project'},
      });
      type Update = ApiContracts[typeof projectUrl]['PUT'];
      type Mutate<T> = T extends {
        mutationFn?: (variables: infer V, ...rest: never) => infer R;
      }
        ? {response: Awaited<R>; variables: V}
        : never;
      // The spec marks this body optional, but leaving it out is a mistake
      expectTypeOf<Mutate<typeof update>['variables']>().toEqualTypeOf<
        NonNullable<Update['data']['body']>
      >();
      expectTypeOf<Mutate<typeof update>['response']>().toEqualTypeOf<
        Update['responses'][200]
      >();

      const remove = apiOptions.mutation(projectUrl, {
        method: 'DELETE',
        path: {organizationIdOrSlug: 'my-org', projectIdOrSlug: 'my-project'},
      });
      expectTypeOf<Mutate<typeof remove>['variables']>().toEqualTypeOf<void>();
    });

    it('rejects methods and path params that the route does not have', () => {
      // @ts-expect-error The teams route has no published DELETE
      apiOptions.mutation(teamsUrl, {method: 'DELETE'});
      // @ts-expect-error projectIdOrSlug is missing
      apiOptions.mutation(projectUrl, {method: 'PUT', path: {organizationIdOrSlug: 'o'}});

      const path = undefined as {organizationIdOrSlug: string} | undefined;
      // @ts-expect-error A path that may be missing leaves the variables' shape unknown
      apiOptions.mutation(teamsUrl, {method: 'POST', path});
    });
  });

  describe('types', () => {
    it('should always require staleTime', () => {
      // @ts-expect-error staleTime is required
      apiOptions.as<unknown>()('/projects/$orgSlug/', {path: {orgSlug: 'my-org'}});
      // @ts-expect-error staleTime is required
      apiOptions.as<unknown>()('/projects/', {});
    });

    it('should not allow invalid/excess path parameters', () => {
      const options = apiOptions.as<never>()('/api-tokens/$tokenId/', {
        staleTime: 0,
        // @ts-expect-error Missing required path parameter
        path: {tokenId: 'my-org', invalidParam: 'invalid'},
      });

      expectTypeOf(options.queryFn).returns.toEqualTypeOf<QueryFunctionResult<never>>();
    });

    it('should require path params for paths with parameters', () => {
      expect(() => {
        const options = apiOptions.as<never>()('/api-tokens/$tokenId/', {
          staleTime: 0,
          // @ts-expect-error Missing required path parameter
          path: {},
        });

        expectTypeOf(options.queryFn).returns.toEqualTypeOf<QueryFunctionResult<never>>();
      }).toThrow('Missing path param: tokenId');
    });

    it('should not allow empty path parameters for paths without parameters', () => {
      const options = apiOptions.as<never>()('/api-tokens/', {
        staleTime: 0,
        // @ts-expect-error Empty path parameters not allowed
        path: {},
      });

      expectTypeOf(options.queryFn).returns.toEqualTypeOf<QueryFunctionResult<never>>();
    });

    it('should not need path params for paths without parameters', () => {
      const options = apiOptions.as<never>()('/api-tokens/', {staleTime: 0});

      expectTypeOf(options.queryFn).returns.toEqualTypeOf<QueryFunctionResult<never>>();
    });

    it('should only allow string path parameters', () => {
      apiOptions.as<never>()('/api-tokens/$tokenId/', {
        staleTime: 0,
        // @ts-expect-error Path parameters must be strings
        path: {tokenId: 123},
      });

      const options = apiOptions.as<never>()('/api-tokens/$tokenId/', {
        staleTime: 0,
        path: {tokenId: 'abc'},
      });

      expectTypeOf(options.queryFn).returns.toEqualTypeOf<QueryFunctionResult<never>>();
    });

    it('should default to never for unknown API paths', () => {
      // @ts-expect-error Unknown API path
      const options = apiOptions.as<never>()('/unknown/$param/', {
        staleTime: 0,
        path: {param: 'value'},
      });

      expectTypeOf(options.queryFn).returns.toEqualTypeOf<QueryFunctionResult<never>>();
    });

    it('should allow providing manual data type', () => {
      const options = apiOptions.as<number>()('/api-tokens/$tokenId/', {
        staleTime: 0,
        path: {tokenId: 'abc'},
      });

      expectTypeOf(options.queryFn).returns.toEqualTypeOf<QueryFunctionResult<number>>();
    });

    it('should disallow unknown path if there are no path params', () => {
      const options = apiOptions.as<number>()('/api-tokens/', {
        staleTime: 0,
        // @ts-expect-error Path is not allowed when there are no path params
        path: {bar: 'baz'},
      });

      expectTypeOf(options.queryFn).returns.toEqualTypeOf<QueryFunctionResult<number>>();
    });

    it('should have a default select that extracts content', () => {
      const options = apiOptions.as<number>()('/api-tokens/$tokenId/', {
        staleTime: 0,
        path: {tokenId: '123'},
      });

      expectTypeOf(options.select).returns.toEqualTypeOf<number>();
    });
  });
});
