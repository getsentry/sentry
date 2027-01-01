# Frontend Development Guide

## Commands

```bash
pnpm run dev-ui                                    # UI only, hot reload, proxies the API to production sentry.io
pnpm run dev                                       # full dev server (needs `devservices up`)

pnpm run typecheck                                 # all TypeScript projects
pnpm run typecheck:mdx                             # .mdx stories

pnpm run lint:js static/app/components/avatar.tsx  # selected files; omit paths for all JS/TS
pnpm --filter @sentry/icons lint                   # Icons: JS/TS and CSS
pnpm --filter @sentry/scraps lint                  # Scraps: JS/TS and CSS
pnpm exec oxfmt <files>                            # format selected files
pnpm run lint:format                               # check formatting for the whole repository
pnpm run fix                                       # auto-fix

pnpm test-ci components/avatar.spec.tsx            # run specific tests
```

- `typecheck` doesn't accept file paths. Don't call `tsc` directly, and run it separately from Rsbuild.
- Always pass `test-ci` the files or directories your change affects. Leave the full suite to CI.
- Run one Jest command at a time across all worktrees and agents. The worker and memory limits apply to each run separately.
- For dev server URLs and environment setup, use the **`setup-dev`** skill.

## Frontend Tech Stack

- **Language**: TypeScript
- **Framework**: React 19
- **Build Tool**: Rsbuild (powered by Rspack)
- **Package management**: pnpm
- **State Management**: React Query (TanStack Query), Zustand
- **Styling**: Emotion (CSS-in-JS)
- **Testing**: Jest, React Testing Library

## Important Files and Directories

- `package.json`: Node.js dependencies and scripts
- `rsbuild.config.ts`: Frontend build configuration
- `tsconfig.json`: TypeScript configuration
- `oxlint.config.ts`: Oxlint configuration
- `oxlint.base.ts`: Shared Oxlint rules used by root and package configs
- `stylelint.config.js`: CSS/styling linting
- `stylelint.base.js`: Shared Stylelint rules used by root and package configs
- **Components**: `static/app/components/{component}/`
- **Views**: `static/app/views/{area}/{page}.tsx`
- **Stores**: `static/app/stores/{store}Store.tsx`
- **Actions**: `static/app/actionCreators/{resource}.tsx`
- **Utils**: `static/app/utils/{utility}.tsx`
- **Types**: `static/app/types/{area}.tsx`
- **API Client**: `static/app/api.tsx`

### Routing

- Routes defined in `static/app/router/routes.tsx`
- Builds, tests, and typechecks use React Router V8.
- Import router APIs and types from `react-router`, and `RouterProvider` from
  `react-router/dom`. Use Sentry's Nuqs adapter from `sentry/router/nuqsAdapter`.
- Import `useNavigate` from `react-router` for new navigation code. The
  [deprecated Sentry wrapper](app/utils/useNavigate.tsx) supports existing callers
  that still pass legacy destinations with `query`.
- Keep using Sentry's routing helpers where required. Use Sentry's
  `reactRouterBrowserTracingIntegration` and `wrapCreateBrowserRouter`.
- Lazy load route components when possible

### Frontend API Calls

Use `apiOptions` with `useQuery` from TanStack Query; `staleTime` is required. Never build or index api query keys by hand: use `apiOptions.queryFilter` for cache filters, and `parseQueryKey`/`safeParseQueryKey` to read a key. For the full guide (conditional fetching, no call-site generics, response headers/pagination) → use the **`frontend-data-fetching`** skill.

### API URLs the Browser Loads Directly

Wrap the URL of any API endpoint that the browser requests without the API client in `resolveHostname()` from `sentry/utils/api/resolveHostname`. That covers download links, `<img>`/`<video>` sources, `window.location`/`window.open` targets, and bare `fetch()` calls. Pass the full `/api/0/...` path directly to `resolveHostname()`. **Never** leave a relative `/api/0/...` URL, and never build one from `api.baseUrl`.

In multi-region SaaS a relative API URL resolves against the organization subdomain, so the control silo's API gateway proxies every request to the cell. `resolveHostname()` picks the host the same way the API client does: the cell host for cell endpoints, the control host for control silo endpoints, and a relative URL without multi-region.

```tsx
// ❌ Goes through the API gateway
<LinkButton href={`/api/0/organizations/${organization.slug}/data-export/${id}/?download=true`} />

// ✅ Goes to the right host
<LinkButton
  href={resolveHostname(
    `/api/0/organizations/${organization.slug}/data-export/${id}/?download=true`
  )}
/>
```

The cell host is cross-origin. A bare `fetch()` needs `credentials: 'include'`, and browsers ignore `<a download>` filenames, so the endpoint must set `Content-Disposition`.

## General Frontend Rules

1. NO Reflux stores
2. NO class components
3. NO CSS files (use [core components](./app/components/core/) or Emotion in edge cases)
4. ALWAYS use TypeScript
5. ALWAYS colocate tests
6. Lazy load routes: `React.lazy(() => import('...'))`

`Menu` from `@sentry/scraps/menu` is an internal presentation primitive for shared controls. In product UI, use `DropdownMenu` for actions, `CompactSelect` for choices, or the form system's `field.Select` for form fields. Use `Menu` directly only when implementing those shared controls.

## Linting

Icons and Scraps own their lint configs and run native Oxlint and Stylelint. Root lint commands and prek route selected files to their owning packages. For file-scoped CSS checks, the root invokes Stylelint directly in each package to avoid its full-scan glob. Use `pnpm run lint:suppressions` at the root for suppression maintenance across all workspaces.

Incubator rules show as warnings in editors but fail `pnpm run lint:js`, prek, and CI. Each workspace's `oxlint-suppressions.json` uses project-relative paths and caps existing debt per file and rule. Missing or empty files mean empty budgets. Successful fixes lower counts automatically. Check budgets with `pnpm run lint:suppressions --ci --base origin/master`, and reduce them with `--prune`. Run `pnpm run lint:suppressions --help` for the other flags.

Never add an inline lint suppression (`oxlint-disable`, `eslint-disable`, `stylelint-disable`) or raise a budget yourself. If you can't satisfy a rule without one, stop and ask the user. The only exception is enrolling a new incubator rule with the **`lint-new`** skill.

### Leave It Better Than You Found It

When you change a file that has `@sentry/scraps/*` entries in `oxlint-suppressions.json`, pay down some of that debt.

1. Finish and verify the requested work first.
2. List the debt in files you already changed: `pnpm run lint:suppressions --backlog --file <path>`.
3. Tell the user in one line what you'll clean up and that they can opt out. Don't wait for a reply. If they opt out, drop it and don't raise it again.
4. Fix up to 5 violations per PR, starting with code you already touched. Follow the fix patterns in the **`lint-fix`** skill.
5. Run `pnpm run lint:suppressions --prune` and commit the cleanup separately, so it's easy to review or revert.

Skip a violation if its fix would change behavior, need edits to files outside the task, or mean rebuilding a component (such as `no-manual-table`). Rounding hardcoded spacing to the nearest token is expected, not a behavior change. If a fix fails checks, revert it and move on.

Skip cleanup entirely for incidents, reverts, and bulk or mechanical changes, or when the user asked for a minimal diff. Leave existing inline suppressions alone.

## Refs

**NEVER read from or write to a ref (`ref.current`) during render.** This breaks the rules of React — render must be pure, and refs are mutable state that React does not track. Reading a ref during render can return stale values across concurrent renders; writing one is a side effect that makes render impure.

- Read and write `ref.current` **only** inside effects (`useEffect`, `useLayoutEffect`) or event handlers/callbacks — never in the render body.
- If you need a value during render, derive it as a `const` from props/state, or lift it into `useState`/`useMemo`. Reach for a ref only for values that must persist across renders **without** triggering one (DOM nodes, timers, previous-value tracking read later in an effect).

```tsx
// ❌ Reading/writing a ref during render
function Component({value}: Props) {
  renderCountRef.current += 1; // side effect during render
  const previous = prevValueRef.current; // stale under concurrent rendering
  prevValueRef.current = value; // write during render
  return <div>{previous}</div>;
}

// ✅ Mutate refs in effects; derive render values
function Component({value}: Props) {
  const prevValueRef = useRef(value);
  useEffect(() => {
    prevValueRef.current = value; // write in an effect
  }, [value]);
  return <div>{value}</div>;
}
```

## UI Patterns

- When implementing advanced copy to clipboard functionality like markdown or JSON, avoid using separate buttons to copy different formats and prefer using sentry/components/copyAsDropdown and provide the different format options.

## Design System

Use core primitives from `@sentry/scraps` instead of hand-rolling styled components for layout and typography. **For the full prop/token reference and worked examples, use the `design-system` skill.**

- **Layout**: use `Flex`, `Grid`, `Stack`, `Container` — never styled `display: flex/grid`.
- **Typography**: use `Text` and `Heading` — never raw `<p>`, `<span>`, `<div>`, or `<h1>`–`<h6>`.
- Prefer component props over the `style` attribute; use `gap`/padding over `margin`.
- Use container responsive props (e.g. `{xs: 'column', md: 'row'}`) instead of styled media queries. Do not add viewport `screen:` keys. When a container query would change existing viewport behavior, leave that code as it is.
- Do not add layout `@media` or `@container` queries to Emotion styles, including tests. Use responsive primitive props. `@media` is allowed for modal sizing in `modalCss`, viewport sizing or placement in the core drawer shell, and non-layout features such as reduced motion, hover, pointer, and color scheme.
- Split layout from typography — compose `Flex`/`Grid` with `Text`/`Heading`; don't couple them in one styled component.
- Product code must not render `Tooltip` from `@sentry/scraps/tooltip` directly; it is for Scraps internals. Use a component's `tooltipProps` (`Button`, `LinkButton`, `Checkbox`, `Tabs`, `FeatureBadge`, ...), `InfoTip`, or `InfoText` (e.g. `<Tag variant="danger"><InfoText variant="danger" title={reason}>Not sent</InfoText></Tag>`).
- Add `*.stories.mdx` stories for new components.
- Use [core components](./app/components/core/) whenever available; reserve Emotion for genuine edge cases.

### Other core components

- **Avatars**: use `<UserAvatar/>`/`<TeamAvatar/>`/`<ProjectAvatar/>`/etc. from `static/app/components/core/avatar` (and `<AvatarList>` for lists) — never raw `<img>`.
- **Disclosure**: use the core `<Disclosure>` component — don't hand-roll expand/collapse.
- **Icons**: import SVG icons from explicit `@sentry/icons` subpaths (for example, `@sentry/icons/add`). Keep SvgIcon-based icons in `static/packages/icons/src`; keep app asset wrappers in `static/app/icons`. The icons package must not depend on scraps or app code. Never inline SVGs. Optimize with svgo/svgomg.
- **Images**: import via the `sentry-images` alias (defined in `rsbuild.config.ts`); keep them in `static/images`, never reference by static path.

For worked examples of all of the above, use the **`design-system`** skill.

## React Testing

`test-ci` runs each workspace with its scoped Jest config, one workspace at a time. File arguments select tests across workspaces. App, lint, and test-support suites share the global CI test list and load balancing. Standalone packages run once on shard 0 in CI. New small standalone suites can use `runOnFirstShard` from `scripts/jestSingleShard.js`; larger suites can use the shared scoped config. Balance reports are written per workspace under `.artifacts/jest-balance/` and merged by CI.

Local runs limit the number of Jest workers and each worker's heap in `scripts/jestLimits.js`, even when `CI=true` or `--maxWorkers` is higher. Use `test-ci` so both limits cover every workspace. Direct `sentry-test` runs that stay in one process skip the heap limit, and standalone packages' own `test` scripts skip both.

`pnpm test` uses one Jest watcher for app, lint, and test-support tests. `pnpm test-all` runs all workspace test scripts once with watch mode disabled.

Writing or editing frontend tests (`*.spec.tsx`, RTL, `MockApiClient`, routing/network tests) → use the **`react-testing`** skill for the full guide (query priority, no hook mocking, fixtures, async assertions, mocking network requests).

Call `render(<Component />)` directly in each test. Do not wrap it in a `renderFoo()` helper: the helper hides what each test renders.

Appearance changes (colors, spacing, sizing, responsive layout) are covered by visual snapshots, not RTL → see the **`react-testing`** skill for the rule and **`generate-snapshot-tests`** for writing them.

## Sentry SDK Instrumentation

Before inventing a key for `Sentry.setTag`/`setContext`, or a span's `setAttribute`, check whether OTel or Sentry already has a standard name for it in `@sentry/conventions`. Reuse existing names so the same attribute remains queryable across producers such as SDKs and Relay.

Find attribute name constants in `@sentry/conventions/attributes/search`, where they are prefixed with `SEARCH_`. Use `span.setAttribute` to attach the value with the existing convention name:

```tsx
import {SEARCH_USER_AGENT__ORIGINAL} from '@sentry/conventions/attributes/search';

span.setAttribute(SEARCH_USER_AGENT__ORIGINAL, navigator.userAgent);
```
