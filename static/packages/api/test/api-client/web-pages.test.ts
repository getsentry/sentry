import { readFileSync } from "node:fs";
import { describe, expect, expectTypeOf, it } from "vitest";
import {
  buildSentryWebPath,
  matchSentryWebPage,
  SENTRY_WEB_PAGES,
  type SentryWebPage,
  type SentryWebPagePath,
} from "@sentry/api/client";

const trace_id = "a".repeat(32);

/** A value for every parameter that a page can have. */
const values = {
  organization_slug: "acme",
  project_slug: "backend",
  dashboard_id: "1",
  issue_id: "2",
  event_id: "b".repeat(32),
  replay_id: "c".repeat(32),
  trace_id,
  version: "app@1.0.0+build/7",
};

it("has the pages that the frontend checks against its routes", () => {
  const pages = new URL("../../../../app/router/apiWebPages.json", import.meta.url);
  expect(SENTRY_WEB_PAGES).toEqual(JSON.parse(readFileSync(pages, "utf8")));
});

describe("buildSentryWebPath", () => {
  it.each([
    ["issue", { issue_id: "2" }, "/organizations/acme/issues/2/", "/issues/2/"],
    ["trace", { trace_id }, `/organizations/acme/explore/traces/trace/${trace_id}/`, `/explore/traces/trace/${trace_id}/`],
    ["projectSettings", { project_slug: "backend" }, "/settings/acme/projects/backend/", "/settings/projects/backend/"],
  ] as const)("builds the %s page, with and without the organization", (page, path, withSlug, onCustomerDomain) => {
    const build = buildSentryWebPath as (page: SentryWebPage, path: Record<string, string>) => string;
    expect(build(page, { ...path, organization_slug: "acme" })).toBe(withSlug);
    expect(build(page, path)).toBe(onCustomerDomain);
  });

  it("keeps each value in one path segment", () => {
    expect(buildSentryWebPath("release", { version: "app@1.0.0+build/7" })).toBe(
      "/explore/releases/app%401.0.0%2Bbuild%2F7/",
    );
    for (const issue_id of ["..", ".", ""]) {
      expect(() => buildSentryWebPath("issue", { issue_id })).toThrow(`Invalid issue_id "${issue_id}"`);
    }
  });

  it("types the parameters of each page", () => {
    expectTypeOf<SentryWebPagePath<"trace">>().toExtend<{ trace_id: string; organization_slug?: string }>();
    // @ts-expect-error the trace page needs a trace_id
    expect(() => buildSentryWebPath("trace", { organization_slug: "acme" })).toThrow("Invalid trace_id");
  });
});

describe("matchSentryWebPage", () => {
  it.each(Object.keys(SENTRY_WEB_PAGES) as SentryWebPage[])("finds the %s page from the path built for it", (page) => {
    const { organization_slug: _, ...onCustomerDomain } = values;
    for (const path of [values, onCustomerDomain]) {
      const link = buildSentryWebPath(page, path);
      const match = matchSentryWebPage(`https://sentry.example.com${link}?query=a#b`);
      expect(match?.page).toBe(page);
      expect(values).toMatchObject(match?.path ?? {});
      expect(match?.path.organization_slug).toBe(path === values ? "acme" : undefined);
    }
  });

  it("narrows the parameters by page", () => {
    const match = matchSentryWebPage(`/organizations/acme/explore/traces/trace/${trace_id}/`);
    if (match?.page !== "trace") throw new Error("expected the trace page");
    expect(match.path.trace_id).toBe(trace_id);
  });

  it.each([
    "/organizations/acme/",
    "/organizations/acme/explore/traces/",
    "/api/0/organizations/acme/issues/",
    "https://",
  ])("finds no page at %s", (url) => {
    expect(matchSentryWebPage(url)).toBeUndefined();
  });
});
