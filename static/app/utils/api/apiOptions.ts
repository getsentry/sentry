import type {SkipToken} from '@tanstack/react-query';
import {infiniteQueryOptions, queryOptions, skipToken} from '@tanstack/react-query';

import {parseLinkHeader} from 'sentry/utils/parseLinkHeader';

import type {ContractApiUrl, ContractResponse} from './apiContracts';
import {apiFetch, apiFetchInfinite} from './apiFetch';
import type {ApiResponse} from './apiFetch';
import {
  API_QUERY_KEY_MARKER,
  type ApiQueryKey,
  type InfiniteApiQueryKey,
  type ParsedQueryKey,
  type QueryKeyEndpointOptions,
} from './apiQueryKey';
import {getApiUrl} from './getApiUrl';
import type {ExtractPathParams, OptionalPathParams} from './getApiUrl';
import type {KnownGetsentryApiUrls} from './knownGetsentryApiUrls';
import type {KnownSentryApiUrls} from './knownSentryApiUrls.generated';

type KnownApiUrl = KnownGetsentryApiUrls | KnownSentryApiUrls;

type Options = QueryKeyEndpointOptions & {staleTime: number | 'static'};

type PathParamOptions<TApiPath extends string> =
  ExtractPathParams<TApiPath> extends never
    ? {path?: never}
    : {path: Record<ExtractPathParams<TApiPath>, string> | SkipToken};

type SegmentPrefixes<TUrl extends string> = TUrl extends `/${infer Segment}/${infer Rest}`
  ? `/${Segment}/` | `/${Segment}${SegmentPrefixes<`/${Rest}`>}`
  : never;

/**
 * A known url, or a known url prefix that ends in `/*` to also match every url below it.
 */
type KnownApiUrlPattern = KnownApiUrl | `${SegmentPrefixes<KnownApiUrl>}*`;

/**
 * Exact urls need every path param. Prefixes may leave params open, but still need
 * a `path` object, so matching every organization is written as `path: {}`.
 */
type PatternPathOptions<TPattern extends string> = TPattern extends `${infer TPrefix}*`
  ? ExtractPathParams<TPrefix> extends never
    ? {path?: never}
    : {path: Partial<Record<ExtractPathParams<TPrefix>, string>>}
  : ExtractPathParams<TPattern> extends never
    ? {path?: never}
    : {path: Record<ExtractPathParams<TPattern>, string>};

type QueryKeyOptions<TPattern extends string> = QueryKeyEndpointOptions &
  PatternPathOptions<TPattern> & {infinite?: true};

function isObject(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function stripUndefinedValues<T extends Record<string, unknown>>(obj: T): T {
  const result: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(obj)) {
    if (value === undefined) {
      continue;
    }
    if (isObject(value)) {
      const stripped = stripUndefinedValues(value);
      if (Object.keys(stripped).length > 0) {
        result[key] = stripped;
      }
      continue;
    }
    result[key] = value;
  }
  // Only drops undefined values and the empty objects they leave behind
  return result as T;
}

function getQueryKeyParams(
  path: KnownApiUrl,
  pathParams: Record<string, string> | SkipToken | undefined,
  options: QueryKeyEndpointOptions
) {
  return {
    url: getApiUrl(path, ...([{path: pathParams}] as OptionalPathParams<KnownApiUrl>)),
    urlParts: path.split('/').filter(Boolean),
    options: stripUndefinedValues({
      ...options,
      path: pathParams === skipToken ? undefined : pathParams,
    }),
  };
}

export const selectJson = <TData>(data: ApiResponse<TData>) => data.json;

export const selectJsonWithHeaders = <TData>(
  data: ApiResponse<TData>
): ApiResponse<TData> => data;

function _apiOptions<
  // eslint-disable-next-line @typescript-eslint/no-unnecessary-type-parameters
  TManualData = never,
  TApiPath extends KnownApiUrl = KnownApiUrl,
  // `apiOptions.as<T>()` passes T. `apiOptions()` passes the
  // response type that `@sentry/api` declares for the route.
  TActualData = TManualData,
>(
  path: TApiPath,
  ...[
    {staleTime, path: pathParams, ...options},
  ]: ExtractPathParams<TApiPath> extends never
    ? [Options & {path?: never}]
    : [Options & PathParamOptions<TApiPath>]
) {
  const queryKey: ApiQueryKey = [
    API_QUERY_KEY_MARKER,
    getQueryKeyParams(path, pathParams, options),
  ];

  return queryOptions({
    queryKey,
    queryFn: pathParams === skipToken ? skipToken : apiFetch<TActualData>,
    enabled: pathParams !== skipToken,
    staleTime,
    select: selectJson,
  });
}

const isExactMatch = (url: KnownApiUrlPattern): url is KnownApiUrl => !url.endsWith('*');

type ApiQueryFilter = {
  readonly exact: false;
  readonly queryKey: readonly [typeof API_QUERY_KEY_MARKER, Partial<ParsedQueryKey>];
};

function queryFilter<TPattern extends KnownApiUrlPattern>(
  ...args: TPattern extends KnownApiUrlPattern
    ? PatternPathOptions<TPattern> extends {path: unknown}
      ? [url: TPattern, options: QueryKeyOptions<TPattern>]
      : [url: TPattern, options?: QueryKeyOptions<TPattern>]
    : never
): ApiQueryFilter;
function queryFilter(
  url: KnownApiUrlPattern,
  {
    path,
    infinite,
    ...options
  }: QueryKeyEndpointOptions & {infinite?: true; path?: Record<string, string>} = {}
): ApiQueryFilter {
  const exact = isExactMatch(url);
  const keyOptions = stripUndefinedValues({...options, path: exact ? undefined : path});

  const params: Partial<ParsedQueryKey> = {
    ...(exact
      ? {url: getApiUrl(url, ...([{path}] as OptionalPathParams<KnownApiUrl>))}
      : {urlParts: url.slice(0, -1).split('/').filter(Boolean)}),
    ...(Object.keys(keyOptions).length > 0 ? {options: keyOptions} : {}),
    ...(infinite ? {infinite} : {}),
  };

  return {queryKey: [API_QUERY_KEY_MARKER, params], exact: false};
}

function parsePageParam<TQueryFnData = unknown>(dir: 'previous' | 'next') {
  // oxlint-disable-next-line react/function-component-definition -- This callback is not a React component.
  return ({headers}: ApiResponse<TQueryFnData>) => {
    const parsed = parseLinkHeader(headers.Link ?? null);
    return parsed[dir]?.results ? parsed[dir] : null;
  };
}

function _apiOptionsInfinite<
  // eslint-disable-next-line @typescript-eslint/no-unnecessary-type-parameters
  TManualData = never,
  TApiPath extends KnownApiUrl = KnownApiUrl,
  TActualData = TManualData,
>(
  path: TApiPath,
  ...[
    {staleTime, path: pathParams, ...options},
  ]: ExtractPathParams<TApiPath> extends never
    ? [Options & {path?: never}]
    : [Options & PathParamOptions<TApiPath>]
) {
  const queryKey: InfiniteApiQueryKey = [
    API_QUERY_KEY_MARKER,
    {...getQueryKeyParams(path, pathParams, options), infinite: true},
  ];

  return infiniteQueryOptions({
    queryKey,
    queryFn: pathParams === skipToken ? skipToken : apiFetchInfinite<TActualData>,
    getPreviousPageParam: parsePageParam('previous'),
    getNextPageParam: parsePageParam('next'),
    initialPageParam: undefined,
    enabled: pathParams !== skipToken,
    staleTime,
  });
}

/**
 * Type-safe factory for TanStack Query options that hit Sentry API endpoints.
 *
 * `apiOptions(path, options)` takes its response type from Sentry's API
 * contract: the 2xx response that `@sentry/api` declares for `GET <path>`, or
 * for an unpublished endpoint that declares a schema, the one in
 * `internalApiRoutes.generated.ts`. Routes without a schema don't typecheck;
 * use `apiOptions.as<T>()` for them.
 *
 * By default, `select` extracts the JSON body. To also access response headers
 * (e.g. `Link` for pagination), override with `selectJsonWithHeaders`.
 *
 * @example Basic usage
 * ```ts
 * const query = useQuery(
 *   apiOptions('/organizations/$organizationIdOrSlug/projects/', {
 *     path: {organizationIdOrSlug: organization.slug},
 *     staleTime: 30_000,
 *   })
 * );
 * // query.data is the response @sentry/api declares for this GET
 * ```
 *
 * @example A route without a schema
 * ```ts
 * const query = useQuery(
 *   apiOptions.as<ApiToken[]>()('/api-tokens/', {staleTime: 30_000})
 * );
 * // query.data is ApiToken[]
 * ```
 *
 * @example Conditional fetching
 * ```ts
 * const query = useQuery(
 *   apiOptions('/projects/$organizationIdOrSlug/$projectIdOrSlug/', {
 *     path: projectSlug
 *       ? {organizationIdOrSlug: organization.slug, projectIdOrSlug: projectSlug}
 *       : skipToken,
 *     staleTime: 30_000,
 *   })
 * );
 * ```
 *
 * @example With response headers (pagination)
 * ```ts
 * const {data} = useQuery({
 *   ...apiOptions.as<Item[]>()('/organizations/$organizationIdOrSlug/items/', {
 *     path: {organizationIdOrSlug: organization.slug},
 *     query: {cursor, per_page: 25},
 *     staleTime: 0,
 *   }),
 *   select: selectJsonWithHeaders,
 * });
 * // data is ApiResponse<Item[]>
 * const items = data?.json ?? [];
 * const pageLinks = data?.headers.Link;
 * ```
 */
export const apiOptions = Object.assign(
  <TApiPath extends ContractApiUrl & KnownApiUrl>(
    path: TApiPath,
    options: Options & PathParamOptions<TApiPath>
  ) => _apiOptions<ContractResponse<TApiPath>, TApiPath>(path, options as never),
  {
    /**
     * Options with a hand-written response type `T`, for routes without a
     * schema and for responses that depend on the request.
     */
    as:
      <TManualData>() =>
      <TApiPath extends KnownApiUrl = KnownApiUrl>(
        path: TApiPath,
        options: Options & PathParamOptions<TApiPath>
      ) =>
        _apiOptions<TManualData>(path, options as never),

    /**
     * Infinite query options with a hand-written response type `T` for each page.
     */
    asInfinite:
      <TManualData>() =>
      <TApiPath extends KnownApiUrl = KnownApiUrl>(
        path: TApiPath,
        options: Options & PathParamOptions<TApiPath>
      ) =>
        _apiOptionsInfinite<TManualData>(path, options as never),

    /**
     * Infinite query options, with each page's response type from the API
     * contract, like `apiOptions()`.
     */
    infinite: <TApiPath extends ContractApiUrl & KnownApiUrl>(
      path: TApiPath,
      options: Options & PathParamOptions<TApiPath>
    ) =>
      _apiOptionsInfinite<ContractResponse<TApiPath>, TApiPath>(path, options as never),

    /**
     * A cache filter for operations such as `invalidateQueries`,
     * `setQueriesData`, and `queryCache.findAll`. Pass it directly to those operations.
     *
     * A url without `*` matches exactly that url, with any other options. A prefix
     * ending in `/*` matches that url and everything below it, and leaves path
     * params that are not passed open.
     *
     * @example
     * ```ts
     * apiOptions.queryFilter('/organizations/$organizationIdOrSlug/repos/', {
     *   path: {organizationIdOrSlug: organization.slug},
     * });
     * apiOptions.queryFilter('/organizations/$organizationIdOrSlug/issues/*', {
     *   path: {organizationIdOrSlug: organization.slug},
     * });
     * ```
     */
    queryFilter,
  }
);
