import type {ApiRoutes} from './apiRoutes.generated';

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
 * Sentry's API operations, keyed by frontend route: the published ones, and the
 * unpublished ones that declare a schema. They come from this commit's backend
 * code. Endpoints without a schema aren't in it.
 */
export type ApiContracts = {
  [TPath in keyof ApiRoutes as FrontendRoute<TPath>]: ApiRoutes[TPath];
};

type SuccessStatus = 200 | 201 | 202 | 203 | 204 | 206;

/**
 * Frontend routes with a GET operation in the API contract.
 */
export type ContractApiUrl = {
  [TRoute in keyof ApiContracts]: ApiContracts[TRoute] extends {GET: unknown}
    ? TRoute
    : never;
}[keyof ApiContracts];

/**
 * The JSON body of a successful `GET <route>`, as the API contract declares it.
 */
export type ContractResponse<TRoute extends ContractApiUrl> =
  ApiContracts[TRoute] extends {GET: {responses: infer TResponses}}
    ? TResponses[Extract<keyof TResponses, SuccessStatus>]
    : never;
