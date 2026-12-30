import type {ApiRoutes} from '@sentry/api';

import type {InternalApiRoutes} from './internalApiRoutes.generated';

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
 * `ApiRoutes` from `@sentry/api`, with the methods it doesn't have taken from
 * `InternalApiRoutes`. The generated file only has those, but it can fall behind a
 * newer `@sentry/api`, so `ApiRoutes` wins where both have a method.
 */
type Routes = {
  [TPath in keyof ApiRoutes | keyof InternalApiRoutes]: (TPath extends keyof ApiRoutes
    ? ApiRoutes[TPath]
    : unknown) &
    (TPath extends keyof InternalApiRoutes
      ? Omit<
          InternalApiRoutes[TPath],
          TPath extends keyof ApiRoutes ? keyof ApiRoutes[TPath] : never
        >
      : unknown);
};

/**
 * Sentry's API operations, keyed by frontend route: those in Sentry's published
 * OpenAPI spec, as of the `@sentry/api` version the app depends on, and the
 * unpublished ones that declare a schema, from the internal spec
 * (`internalApiRoutes.generated.ts`). Endpoints without a schema aren't in it.
 */
export type ApiContracts = {
  [TPath in keyof Routes as FrontendRoute<TPath>]: Routes[TPath];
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
