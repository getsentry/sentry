# Scraps

Scraps is the implementation of Sentry's design system. It contains the components, themes, and design tokens used to build Sentry's product interface.

The source code is open, but the system is designed for Sentry and is not intended for use in other products. This package is not a general-purpose design system.

## Development in Sentry

The package source lives in [src](./src). Component docs (`.mdx`) sit next to their components and render in the app's Scraps viewer; `.npmignore` and the build config keep them out of the published package.

Move components, their tests, and their docs into `src` as they become isolated. The [Scraps contribution guide](../../app/components/core/overview/contributing.mdx) covers component contributions and the Figma process for changing design tokens.

Run package checks from the repository root:

```sh
pnpm --dir static/packages/scraps test
pnpm --dir static/packages/scraps typecheck
```

Typechecking checks source and tests together and emits declarations into the
ignored `.types` directory. The app uses these declarations through a TypeScript
project reference. Run `pnpm run typecheck` to check the full project in
dependency order. The release build continues to use `dist`.

To check package imports through the Sentry app's aliases, run the app integration test:

```sh
pnpm test-ci static/app/components/core/scraps.spec.tsx
```

## Build and pack

```sh
pnpm --dir static/packages/scraps pack --pack-destination .artifacts
```

The `prepack` hook builds JavaScript and declarations with
[Rslib](./rslib.config.mjs), including from a clean checkout. The package ships `dist`, the font stylesheet and WOFF2 assets, the manifest, README, and licenses.

The `exports` field in [package.json](./package.json) defines the published API.
Import from its explicit subpaths, including `@sentry/scraps/code/inlineCode`
and `@sentry/scraps/hotkey/kbd`. The package has no root export; unlisted module
paths remain private.
Add an entry only when its runtime and type dependencies belong to the package
or are declared dependencies. Both `Hotkey` and `Kbd` are isolated and exported
from `@sentry/scraps/hotkey`; `Kbd` also has its own `@sentry/scraps/hotkey/kbd`
entry point. App stories cover more components than this API. Published consumers
have no fallback to app components.

Consumers provide Emotion's `ThemeProvider` with `lightTheme` or `darkTheme`.
Load Rubik, Roboto Mono, and their metric-adjusted fallbacks in your app stylesheet.

```css
@import '@sentry/scraps/fonts.css';
```

The stylesheet uses relative URLs to separate WOFF2 files. For direct asset imports, use paths such as `@sentry/scraps/fonts/rubik-variable.woff2`.

To self-host without a bundler, copy `fonts.css` and the `fonts/` directory from the installed package into the same public directory, then link to `fonts.css` in your page. Keep `fonts/OFL.txt` with the font files.

## Theme CSS

`@sentry/scraps/theme.css` is the one stylesheet a page needs: it loads
`fonts.css`, the theme variables, and a small reset in `@layer scraps.reset`
(`box-sizing`, body margin, and body font and colors from the variables).
Unlayered styles override the reset. Layers that are declared after `scraps`
also override it, so with Tailwind import `theme.css` before `tailwindcss`:

```css
@import '@sentry/scraps/theme.css';
@import 'tailwindcss';
```

Each part also has its own export: `@sentry/scraps/fonts.css`,
`@sentry/scraps/variables.css`, and `@sentry/scraps/reset.css`. The reset reads
the variables, so load `variables.css` with it.

## Theme CSS variables

`@sentry/scraps/variables.css` declares the theme's semantic tokens as `--scraps-*`
custom properties in `@layer scraps.tokens`. It is generated from the
[design tokens](https://github.com/getsentry/design-engineering/tree/main/packages/tokens);
do not edit `src/theme/variables.css` or `src/theme/variables.tsx` by hand.

```css
@import '@sentry/scraps/variables.css';

.panel {
  padding: var(--scraps-space-md);
  background: var(--scraps-background-primary);
}
```

The nearest ancestor's `data-color-scheme` attribute picks the values: none or
`light` is light, `dark` is dark, and `system` follows `prefers-color-scheme`.
In dark mode, the nearest ancestor's `data-theme-dark` attribute (`ash` or
`midnight`) picks a dark theme; any other value or none keeps the default dark
theme. Scheme values live in `@layer colorScheme` and theme overrides in
`@layer themeVariant`, both inside `scraps.tokens`.
`themeVariables` from `@sentry/scraps/theme` has the same shape as the theme's
`tokens` and `shadow`, with `var(--scraps-*)` values. Components still read
literal values from the Emotion theme, so loading this file does not change
how they render yet.

## shadcn/ui theme

The repository root `registry.json` makes getsentry/sentry a shadcn GitHub
registry. Its `scraps` item installs `@sentry/scraps`, imports `theme.css` into
Tailwind's `base` layer so utilities still override it, and points the CSS variables that stock shadcn/ui components read at `--scraps-*`
variables. It also adds `success`, `warning`, and `promotion` colors, Scraps
radii, and the Rubik and Roboto Mono font stacks.

```sh
pnpm dlx shadcn@latest add getsentry/sentry/scraps
```

Like Scraps components, shadcn components then follow `data-color-scheme` and
`data-theme-dark` (see [Theme CSS variables](#theme-css-variables)), not the
`.dark` class. The `scraps/theme-provider` item replaces the
`components/theme-provider.tsx` from shadcn's Vite dark mode guide. It keeps the
same `ThemeProvider` and `useTheme` API, wraps the app in `ScrapsProvider`, and
sets both `data-color-scheme` and the `.dark` class on `<html>`, so Scraps
colors and Tailwind's `dark:` variant switch together. The guide's `ModeToggle`
works unchanged.

```sh
pnpm dlx shadcn@latest add getsentry/sentry/scraps/theme-provider
```

The theme loads the bundled Rubik and Roboto Mono fonts through `theme.css`.

[registry.json](./registry.json) is generated from `themeVariables`, and a test
fails when it is stale or names a variable that theme.css doesn't declare.
Regenerate it after token changes:

```sh
pnpm --dir static/packages/scraps build:registry
```

The same registry is also hosted at `https://scraps.sentry.dev/r/{name}.json`,
which [vercel.json](./vercel.json) builds from master with
`build:registry:hosted`. Map the `@sentry` namespace to it in `components.json`:

```json
{"registries": {"@sentry": "https://scraps.sentry.dev/r/{name}.json"}}
```

Then `pnpm dlx shadcn@latest add @sentry/scraps @sentry/scraps/button` installs
the theme and a Scraps `Button` at `components/ui/scraps/button.tsx`.

Scraps components read their theme from [`ScrapsProvider`](#scrapsprovider),
so wrap the app in it before rendering them.

## shadcn/ui components

Each item installs a re-export of a Scraps component at
`components/ui/scraps/<name>.tsx`. Render them inside `ScrapsProvider`, which the
`scraps/theme-provider` item sets up.

### Link

```sh
pnpm dlx shadcn@latest add getsentry/sentry/scraps/link
```

Without a router, `Link` renders `<a href>`. To navigate client-side, wrap the
app in `LinkBehaviorContextProvider` with a component that renders your router's
link, and pass `replace`, `preventScrollReset`, and `state` on to it.
`useResolveLinkHref` turns a `to` object into an href string. With React Router:

```tsx
import {Link as RouterLink} from 'react-router';

import {
  Link,
  LinkBehaviorContextProvider,
  type LinkProps,
  useResolveLinkHref,
} from '@/components/ui/scraps/link';

function AppLink({to, ...props}: LinkProps) {
  const resolveHref = useResolveLinkHref();
  return <RouterLink {...props} to={resolveHref(to)} />;
}

const linkBehavior = {component: AppLink, behavior: (props: LinkProps) => props};

<LinkBehaviorContextProvider value={linkBehavior}>
  <Link to={{pathname: '/issues/', query: {query: 'is:unresolved'}}}>Issues</Link>
</LinkBehaviorContextProvider>;
```

`@sentry/scraps` installs its own `@types/react`. If spreading `LinkProps` onto
your router's link fails with "Types of property 'ref' are incompatible",
override `@types/react` to your app's version so there is only one copy.

## Date and duration formatting

Components and plain formatters share the same presentation options:

```tsx
import {DateTime, formatDateTime} from '@sentry/scraps/dateTime';
import {getDuration} from '@sentry/scraps/duration';

const date = '2025-01-01T12:00:00Z';
formatDateTime(date, {timezone: 'America/New_York', mode: 'time'});
<DateTime date={date} mode="time" precision="second" />;
getDuration(65, {precision: 1, style: 'short'}); // "1.1min"
getDuration(55, {minimumUnit: 'minute'}); // "1 minute"
```

Dates accept a `Date`, epoch milliseconds, or an ISO timestamp with an explicit
`Z` or UTC offset. Offset-free strings, calendar-only dates, invalid dates, and
unknown timezone identifiers return `Invalid date`.

Use `mode` to choose `dateTime`, `date`, or `time`. Time precision is
`minute`, `second`, or `millisecond`; year display is `auto`, `always`, or
`never`. Set `timezone: 'UTC'` for UTC output and `clock` to `'12'` or
`'24'`. UTC output includes its timezone label by default; `showTimezone`
controls the label explicitly. Formatting-engine types and patterns are private.

Parsing and timezone conversion use a private Temporal ponyfill, without changing
browser globals. Rendering preserves Intl's locale-specific date order, literal
characters, and time punctuation while honoring the configured clock. French
output includes `1 janv. 2025` and `1:05:06,123 PM`; Japanese output includes
`2025年1月1日` and `午後1:05`. These locale conventions replace Moment's fixed
month-first layout. Timezone labels use Intl by default. An application can supply
`getTimezoneAbbreviation(epochMilliseconds, timezone, locale)` in its formatting snapshot
to retain its existing labels. Returning `undefined` uses the Intl fallback.
Sentry supplies its already-loaded timezone lookup, preserving labels such as
`AEDT`, `AEST`, and `+0545` without adding Moment or a timezone dataset to Scraps.

Without configuration, dates use UTC and a 12-hour clock. Applications call
`configureFormatting` before rendering with one source. Its `getSnapshot`
returns the same object until preferences change, and `subscribe` notifies
consumers after a new snapshot is ready. Each snapshot contains `timezone`,
`clock`, `locale`, and matching `messages` with `t`, `tn`, and `pgettext`.
The source feeds a Zustand store shared by plain formatters and React consumers.
Plain formatters read its current snapshot; React consumers subscribe to changes.
The cleanup returned by `configureFormatting` disconnects the source and restores
the previous snapshot.

`DateTimeProvider` accepts partial timezone and clock overrides and inherits
unspecified values from its parent. Explicit component or function options win
over defaults. Use `useDateTimeFormatter()` to bind a formatter to the nearest
provider for callbacks and copied text. A free `formatDateTime` call reads
application preferences, without a React subtree's overrides.

`getDuration` accepts seconds and uses the same configured messages. Its
`minimumUnit` is a unit name such as `'millisecond'` or `'minute'`, and its
`style` is `'long'`, `'short'`, or `'narrow'`. The default style is long,
the minimum is one millisecond, and `precision` controls decimal places.
Month and year conversions remain approximate elapsed durations.

## ScrapsProvider

Wrap the app once in `ScrapsProvider` and import `@sentry/scraps/theme.css`
in your stylesheet (see [Theme CSS](#theme-css)). It sets up the theme and
mounts the hosts that `openModal()`, `openConfirmModal()`, `toast()`, and
`useDrawer().openDrawer()` render into. Without those hosts the calls do
nothing, and development builds log a warning.

```tsx
import {ScrapsProvider} from '@sentry/scraps/provider';

<ScrapsProvider colorScheme="system">
  <App />
</ScrapsProvider>;
```

- `colorScheme` (`light`, `dark`, or `system`, the default), `dark`, and
  `light` set the theme. The provider writes them to `<html>` as
  `data-color-scheme`, `data-theme-dark`, and `data-theme-light`.
- `link` renders `Link` and `Tabs` destinations through your router, for
  example `{component: RouterLink, behavior: props => props}`.
- `onCursor` is the default `Pagination` handler, usually a URL update.
- `location` is the current route. Drawers close when its pathname changes.
- `dateTime` sets the timezone and clock for `DateTime`.

### ThemeScope

`ThemeScope` from `@sentry/scraps/theme` gives a subtree its own scheme, for
example a dark panel on a light page. Values that aren't set come from the
nearest parent scope. Tooltips and menus that portal out of the scope keep its
scheme.

```tsx
import {ThemeScope} from '@sentry/scraps/theme';

<ThemeScope colorScheme="dark">
  <Panel />
</ThemeScope>;
```

## Prepare a release

Run the `Release` GitHub workflow and select the `static/packages/scraps` workspace.
Leave the version blank to use the workspace's automatic versioning policy.
Craft uses conventional commits to choose the next version and update
[CHANGELOG.md](./CHANGELOG.md). To override the version, enter an exact version
or `major`, `minor`, `patch`, or `auto`.
