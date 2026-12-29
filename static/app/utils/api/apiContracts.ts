import type {ApiRoutes} from '@sentry/api';

import type {RequestMethod} from './apiQueryKey';

/**
 * `organization_id_or_slug` → `organizationIdOrSlug`.
 */
type CamelCase<TName extends string> = TName extends `${infer THead}_${infer TTail}`
  ? `${THead}${Capitalize<CamelCase<TTail>>}`
  : TName;

/**
 * An OpenAPI path in the frontend's route syntax:
 * `/organizations/{organization_id_or_slug}/` → `/organizations/$organizationIdOrSlug/`,
 * the form `KnownSentryApiUrls` uses.
 */
type FrontendRoute<TPath extends string> =
  TPath extends `${infer TBefore}{${infer TParam}}${infer TAfter}`
    ? `${TBefore}$${CamelCase<TParam>}${FrontendRoute<TAfter>}`
    : TPath;

/**
 * `ApiRoutes` from `@sentry/api`, keyed by frontend route. It describes the
 * endpoints in Sentry's published OpenAPI spec, as of the `@sentry/api` version
 * the app depends on. Private endpoints aren't in it.
 */
export type ApiContracts = {
  [TPath in keyof ApiRoutes as FrontendRoute<TPath>]: ApiRoutes[TPath];
};

type SuccessStatus = 200 | 201 | 202 | 203 | 204 | 206;

/**
 * Frontend routes with a published GET operation.
 */
export type ContractApiUrl = {
  [TRoute in keyof ApiContracts]: ApiContracts[TRoute] extends {GET: unknown}
    ? TRoute
    : never;
}[keyof ApiContracts];

type OperationResponse<TOperation> = TOperation extends {responses: infer TResponses}
  ? TResponses[Extract<keyof TResponses, SuccessStatus>]
  : never;

/**
 * The JSON body of a successful `GET <route>`, as the published spec declares it.
 */
export type ContractResponse<TRoute extends ContractApiUrl> =
  ApiContracts[TRoute] extends {GET: infer TOperation}
    ? OperationResponse<TOperation>
    : never;

export type MutationMethod = Exclude<RequestMethod, 'GET'>;

/**
 * Frontend routes with a published operation that isn't a GET.
 */
export type ContractMutationUrl = {
  [TRoute in keyof ApiContracts]: Extract<
    keyof ApiContracts[TRoute],
    MutationMethod
  > extends never
    ? never
    : TRoute;
}[keyof ApiContracts];

export type ContractMutationMethod<TRoute extends ContractMutationUrl> = Extract<
  keyof ApiContracts[TRoute],
  MutationMethod
>;

/**
 * The JSON body of a successful `<method> <route>`.
 */
export type ContractMutationResponse<
  TRoute extends ContractMutationUrl,
  TMethod extends ContractMutationMethod<TRoute>,
> = OperationResponse<ApiContracts[TRoute][TMethod]>;

/**
 * The request body that `<method> <route>` takes, or `void` when it takes none.
 *
 * The spec marks a body optional when all its fields are. It's required here, so
 * `mutate()` can't leave it out by accident; pass `{}` to send an empty one.
 */
export type ContractMutationBody<
  TRoute extends ContractMutationUrl,
  TMethod extends ContractMutationMethod<TRoute>,
> = ApiContracts[TRoute][TMethod] extends {data: {body?: infer TBody}}
  ? [Exclude<TBody, undefined>] extends [never]
    ? void
    : Exclude<TBody, undefined>
  : void;
