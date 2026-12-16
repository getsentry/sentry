import { readFileSync } from "node:fs";
import { expect, expectTypeOf, test } from "vitest";
import { SENTRY_SCOPES, type SentryScope } from "@sentry/api";

const spec = JSON.parse(readFileSync(new URL("../spec/openapi-derefed.json", import.meta.url), "utf8"));

test("exports the spec's SentryApiScope enum", () => {
  expect(SENTRY_SCOPES).toEqual(spec.components.schemas.SentryApiScope.enum);
  // Operations leave these out of their security requirements.
  expect(SENTRY_SCOPES).toEqual(expect.arrayContaining(["dashboard:read", "org:tokens"]));
  expectTypeOf<"org:read">().toExtend<SentryScope>();
  expectTypeOf<"not:a-scope">().not.toExtend<SentryScope>();
});
