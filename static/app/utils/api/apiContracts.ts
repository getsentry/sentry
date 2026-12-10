import type {ApiRoutes} from '@sentry/api';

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

/**
 * The JSON body of a successful `GET <route>`, as the published spec declares it.
 */
export type ContractResponse<TRoute extends ContractApiUrl> =
  ApiContracts[TRoute] extends {GET: {responses: infer TResponses}}
    ? TResponses[Extract<keyof TResponses, SuccessStatus>]
    : never;
