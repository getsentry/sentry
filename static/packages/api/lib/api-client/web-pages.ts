/**
 * Paths of Sentry's web pages: build the link to one, or find the page that a
 * link opens. An organization's pages have its slug in the path, except on a
 * customer domain such as `acme.sentry.io`, where the host names it.
 */

import { API_BASE_PATH } from "../api-base-path.gen.js";
import { createOperationMatcher } from "../operation-match.js";
import { encodeApiPathSegment } from "./api-path.js";
import { UserInputError } from "./errors.js";
import { SENTRY_WEB_PAGES } from "./web-page-templates.js";

export { SENTRY_WEB_PAGES } from "./web-page-templates.js";

/** Name of a web page, such as `trace`. */
export type SentryWebPage = keyof typeof SENTRY_WEB_PAGES;

type ParameterOf<Template extends string> = Template extends `${string}{${infer Name}}${infer Rest}`
  ? Name | ParameterOf<Rest>
  : never;

type Parameter<Page extends SentryWebPage> = ParameterOf<(typeof SENTRY_WEB_PAGES)[Page]>;

const ORGANIZATION = "organization_slug";

/** The template of the same page on a customer domain. */
function onCustomerDomain(template: string): string {
  return template.replace(`/organizations/{${ORGANIZATION}}/`, "/").replace(`/{${ORGANIZATION}}/`, "/");
}

/** A page's path parameters. A customer domain leaves out `organization_slug`. */
export type SentryWebPagePath<Page extends SentryWebPage> =
  Readonly<Record<Exclude<Parameter<Page>, typeof ORGANIZATION>, string>> & {
    readonly [ORGANIZATION]?: string;
  };

/**
 * The path of a web page, with its parameters encoded. Append it to the
 * organization's `links.organizationUrl`.
 *
 * Without `organization_slug`, it is the path on a customer domain. The path
 * with the slug also works there: Sentry redirects it.
 */
export function buildSentryWebPath<Page extends SentryWebPage>(page: Page, path: SentryWebPagePath<Page>): string {
  const template: string = SENTRY_WEB_PAGES[page];
  const values: Readonly<Record<string, string | undefined>> = path;
  return (values[ORGANIZATION] === undefined ? onCustomerDomain(template) : template).replaceAll(
    /\{(\w+)\}/g,
    (_, name: string) => {
      const encoded = encodeApiPathSegment(values[name] ?? "");
      if (!encoded) throw new UserInputError(`Invalid ${name} "${values[name] ?? ""}" for the ${page} page.`);
      return encoded;
    },
  );
}

/** The page a link opens, and its decoded path parameters. */
export type SentryWebPageMatch = {
  [Page in SentryWebPage]: { readonly page: Page; readonly path: SentryWebPagePath<Page> };
}[SentryWebPage];

const findPage = /* @__PURE__ */ createOperationMatcher(
  /* @__PURE__ */ Object.entries(SENTRY_WEB_PAGES).flatMap(([page, template]) =>
    [template, onCustomerDomain(template)].map((path) => ({ method: "GET", page, path })),
  ),
);

/**
 * The web page that a URL or path opens, or undefined for any other. It reads
 * only the path: the caller decides whether it trusts the host, and reads the
 * query itself.
 */
export function matchSentryWebPage(url: string): SentryWebPageMatch | undefined {
  // Resolves a bare path; the origin itself is never used.
  const base = "https://placeholder.invalid";
  // The matcher drops this prefix, but API routes are not web pages.
  if (!URL.canParse(url, base) || new URL(url, base).pathname.startsWith(`${API_BASE_PATH}/`)) return;
  const match = findPage("GET", url);
  return match && ({ page: match.operation.page, path: match.params } as SentryWebPageMatch);
}
